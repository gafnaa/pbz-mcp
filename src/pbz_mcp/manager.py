"""Offline management utilities for Phantom Blade Zero: save backups, mod/config manager, launcher, crash diagnostics."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import shutil
import subprocess
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from .bridge import PBZBridgeClient
from .config import PBZConfig
from .game_info import get_process_status

SAFE_CONFIG_EXTENSIONS = {".ini", ".json", ".txt", ".cfg", ".toml"}
IGNORED_CONFIG_NAMES = {"enabled.txt", "license.txt", "readme.txt", "mods.txt"}
PROTECTED_MOD_DIRS = {"shared"}

_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_MOD_TAG_RE = re.compile(r"\[Lua\]\s*\[([^\]]+)\]")
_ISSUE_RE = re.compile(
    r"(error|exception|failed|crash|stack traceback|attempt to|slow tick|timeout|fatal)",
    re.IGNORECASE,
)


class ManagerError(RuntimeError):
    """Raised when an offline management operation fails validation or safety checks."""


def _backups_root(config: PBZConfig) -> Path:
    return config.saved_root / "PBZMcpBackups"


def _slugify(label: str) -> str:
    cleaned = _SLUG_RE.sub("-", label.strip()).strip("-_")
    return (cleaned or "manual")[:40]


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_running_default() -> bool:
    return bool(get_process_status().get("running"))


# ---------------------------------------------------------------------------
# Save Backup & Restore
# ---------------------------------------------------------------------------
def backup_saves(config: PBZConfig, label: str = "manual") -> dict[str, Any]:
    """Create a timestamped backup of ProjectPBZ\\Saved\\SaveGames and top-level *.sav files."""
    if not config.saved_root.exists():
        raise ManagerError(f"Saved directory does not exist: {config.saved_root}")

    slug = _slugify(label)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:19]
    backup_name = f"{stamp}_{slug}"
    dest = _backups_root(config) / backup_name
    dest.mkdir(parents=True, exist_ok=False)

    files_meta: list[dict[str, Any]] = []
    total_bytes = 0

    # Copy top-level *.sav settings files
    for sav in sorted(config.saved_root.glob("*.sav")):
        if sav.is_file():
            target = dest / sav.name
            shutil.copy2(sav, target)
            size = target.stat().st_size
            total_bytes += size
            files_meta.append(
                {
                    "rel_path": sav.name,
                    "scope": "settings",
                    "size_bytes": size,
                    "sha256": _sha256_file(target),
                }
            )

    # Copy SaveGames directory tree
    if config.saves_dir.exists():
        dest_saves = dest / "SaveGames"
        for src in sorted(config.saves_dir.rglob("*")):
            if src.is_file():
                rel = src.relative_to(config.saves_dir)
                target = dest_saves / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, target)
                size = target.stat().st_size
                total_bytes += size
                files_meta.append(
                    {
                        "rel_path": str(Path("SaveGames") / rel).replace("\\", "/"),
                        "scope": "savegame",
                        "size_bytes": size,
                        "sha256": _sha256_file(target),
                    }
                )

    meta = {
        "name": backup_name,
        "label": label,
        "created_at": dt.datetime.now().isoformat(timespec="seconds"),
        "file_count": len(files_meta),
        "total_bytes": total_bytes,
        "files": files_meta,
    }
    (dest / "backup_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return {
        "name": backup_name,
        "label": label,
        "created_at": meta["created_at"],
        "file_count": len(files_meta),
        "total_bytes": total_bytes,
        "path": str(dest),
    }


def list_backups(config: PBZConfig) -> dict[str, Any]:
    """List all save backups created under ProjectPBZ\\Saved\\PBZMcpBackups."""
    root = _backups_root(config)
    if not root.exists():
        return {"backups_dir": str(root), "count": 0, "backups": []}

    backups: list[dict[str, Any]] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name, reverse=True):
        if not entry.is_dir():
            continue
        meta_file = entry / "backup_meta.json"
        if meta_file.exists():
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                backups.append(
                    {
                        "name": meta.get("name", entry.name),
                        "label": meta.get("label", ""),
                        "created_at": meta.get("created_at", ""),
                        "file_count": meta.get("file_count", 0),
                        "total_bytes": meta.get("total_bytes", 0),
                        "path": str(entry),
                    }
                )
                continue
            except (json.JSONDecodeError, OSError):
                pass
        st = entry.stat()
        backups.append(
            {
                "name": entry.name,
                "label": "",
                "created_at": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                "file_count": sum(1 for p in entry.rglob("*") if p.is_file()),
                "total_bytes": sum(p.stat().st_size for p in entry.rglob("*") if p.is_file()),
                "path": str(entry),
            }
        )

    return {"backups_dir": str(root), "count": len(backups), "backups": backups}


def restore_backup(
    config: PBZConfig,
    backup_name: str,
    create_safety_backup: bool = True,
    is_game_running_fn: Callable[[], bool] = _is_running_default,
) -> dict[str, Any]:
    """Restore a save backup safely (blocks if PBZ.exe is running; optionally creates a pre-restore safety backup)."""
    if not backup_name or "/" in backup_name or "\\" in backup_name or ".." in backup_name:
        raise ManagerError(f"Invalid backup_name: {backup_name!r}")

    if is_game_running_fn():
        raise ManagerError(
            "Cannot restore save backup while PBZ.exe is running. Close Phantom Blade Zero first to prevent save corruption."
        )

    root = _backups_root(config).resolve()
    src = (root / backup_name).resolve()
    if not src.is_relative_to(root) or not src.is_dir():
        raise ManagerError(f"Backup not found: {backup_name}")

    safety_backup = None
    if create_safety_backup:
        safety_backup = backup_saves(config, label="auto-pre-restore")

    restored_files = 0
    # Restore top-level *.sav files
    for sav in sorted(src.glob("*.sav")):
        if sav.is_file():
            shutil.copy2(sav, config.saved_root / sav.name)
            restored_files += 1

    # Restore SaveGames directory
    src_saves = src / "SaveGames"
    if src_saves.is_dir():
        config.saves_dir.mkdir(parents=True, exist_ok=True)
        for item in sorted(src_saves.rglob("*")):
            if item.is_file():
                rel = item.relative_to(src_saves)
                target = config.saves_dir / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, target)
                restored_files += 1

    return {
        "restored_from": backup_name,
        "restored_files": restored_files,
        "safety_backup": safety_backup["name"] if safety_backup else None,
    }


# ---------------------------------------------------------------------------
# UE4SS Mod Enable/Disable & Config Management
# ---------------------------------------------------------------------------
def set_mod_enabled(
    config: PBZConfig,
    mod_name: str,
    enabled: bool,
    is_game_running_fn: Callable[[], bool] = _is_running_default,
) -> dict[str, Any]:
    """Enable or disable an installed UE4SS mod via mods.txt or enabled.txt."""
    if not mod_name or "/" in mod_name or "\\" in mod_name or ".." in mod_name:
        raise ManagerError(f"Invalid mod_name: {mod_name!r}")
    if mod_name.lower() in PROTECTED_MOD_DIRS:
        raise ManagerError(f"Refusing to toggle protected UE4SS directory: {mod_name}")

    mod_dir = config.mods_dir / mod_name
    if not mod_dir.is_dir():
        raise ManagerError(f"UE4SS mod directory not found: {mod_dir}")

    mods_txt = config.mods_dir / "mods.txt"
    used_mods_txt = False
    previous_enabled = False

    if mods_txt.exists():
        lines = mods_txt.read_text(encoding="utf-8", errors="replace").splitlines()
        updated_lines: list[str] = []
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith(";") and ":" in stripped:
                k, v = stripped.split(":", 1)
                if k.strip().lower() == mod_name.lower():
                    used_mods_txt = True
                    previous_enabled = v.strip() == "1"
                    updated_lines.append(f"{k.strip()} : {1 if enabled else 0}")
                    continue
            updated_lines.append(line)

        if used_mods_txt:
            mods_txt.write_text("\n".join(updated_lines) + "\n", encoding="utf-8")

    if not used_mods_txt:
        enabled_txt = mod_dir / "enabled.txt"
        previous_enabled = enabled_txt.exists()
        if enabled:
            enabled_txt.write_text("", encoding="utf-8")
        else:
            enabled_txt.unlink(missing_ok=True)

    return {
        "mod_name": mod_name,
        "previous_enabled": previous_enabled,
        "enabled": enabled,
        "changed": previous_enabled != enabled,
        "mechanism": "mods.txt" if used_mods_txt else "enabled.txt",
        "restart_required": is_game_running_fn(),
    }


def _resolve_safe_game_file(config: PBZConfig, relative_path: str) -> Path:
    if not relative_path or relative_path.startswith(("/", "\\")):
        raise ManagerError("relative_path must be a relative path inside the PBZ game directory.")
    root = config.game_dir.resolve()
    target = (root / relative_path).resolve()
    if not target.is_relative_to(root):
        raise ManagerError(f"Access denied: path escapes game directory ({relative_path})")
    return target


def list_mod_configs(config: PBZConfig, mod_name: str | None = None) -> dict[str, Any]:
    """List readable mod/UE4SS/ReShade configuration files inside the PBZ install directory."""
    root = config.game_dir.resolve()
    found: list[dict[str, Any]] = []

    def add_file(path: Path, group: str) -> None:
        if not path.is_file():
            return
        if path.suffix.lower() not in SAFE_CONFIG_EXTENSIONS:
            return
        if path.name.lower() in IGNORED_CONFIG_NAMES:
            return
        st = path.stat()
        rel = str(path.resolve().relative_to(root)).replace("\\", "/")
        found.append(
            {
                "group": group,
                "name": path.name,
                "relative_path": rel,
                "size_bytes": st.st_size,
                "modified": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            }
        )

    if mod_name:
        mod_dir = config.mods_dir / mod_name
        if not mod_dir.is_dir():
            raise ManagerError(f"UE4SS mod not found: {mod_name}")
        for p in sorted(mod_dir.iterdir()):
            add_file(p, f"mod:{mod_name}")
    else:
        # UE4SS root configs
        for name in ("UE4SS-settings.ini", "MemberVariableLayout.ini"):
            add_file(config.ue4ss_dir / name, "ue4ss")
        # Per-mod top-level configs (skip huge data files and ipc/scripts)
        if config.mods_dir.is_dir():
            for entry in sorted(config.mods_dir.iterdir(), key=lambda p: p.name.lower()):
                if not entry.is_dir() or entry.name.lower() in PROTECTED_MOD_DIRS:
                    continue
                for p in sorted(entry.iterdir()):
                    add_file(p, f"mod:{entry.name}")
        # ReShade configs next to PBZ.exe
        steam_dir = config.exe_path.parent
        if steam_dir.is_dir():
            for p in sorted(steam_dir.glob("ReShade*.ini")):
                add_file(p, "reshade")

    return {"game_dir": str(config.game_dir), "count": len(found), "configs": found}


def read_mod_config(config: PBZConfig, relative_path: str, max_bytes: int = 131072) -> dict[str, Any]:
    """Read a mod/game config file scoped strictly within the PBZ directory."""
    target = _resolve_safe_game_file(config, relative_path)
    if not target.is_file():
        raise ManagerError(f"Config file not found: {relative_path}")
    if target.suffix.lower() not in SAFE_CONFIG_EXTENSIONS:
        raise ManagerError(
            f"Unsupported config extension '{target.suffix}'. Allowed: {sorted(SAFE_CONFIG_EXTENSIONS)}"
        )
    size = target.stat().st_size
    if size > max_bytes:
        raise ManagerError(f"Config file too large ({size} bytes > {max_bytes} byte limit): {relative_path}")
    content = target.read_text(encoding="utf-8", errors="replace")
    return {
        "relative_path": relative_path.replace("\\", "/"),
        "size_bytes": size,
        "content": content,
    }


def update_mod_config(
    config: PBZConfig,
    relative_path: str,
    content: str,
    create_backup: bool = True,
) -> dict[str, Any]:
    """Safely update a config file within the PBZ directory with optional .bak backup."""
    target = _resolve_safe_game_file(config, relative_path)
    if target.suffix.lower() not in SAFE_CONFIG_EXTENSIONS:
        raise ManagerError(
            f"Refusing to write non-config extension '{target.suffix}'. Allowed: {sorted(SAFE_CONFIG_EXTENSIONS)}"
        )
    backup_path = None
    if create_backup and target.is_file():
        bak = target.with_name(target.name + ".bak")
        shutil.copy2(target, bak)
        backup_path = str(bak)

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return {
        "relative_path": relative_path.replace("\\", "/"),
        "bytes_written": target.stat().st_size,
        "backup_path": backup_path,
    }


# ---------------------------------------------------------------------------
# Game Launcher & Crash Diagnostician
# ---------------------------------------------------------------------------
def launch_game(
    config: PBZConfig,
    bridge: PBZBridgeClient | None = None,
    wait_for_bridge_sec: float = 0.0,
) -> dict[str, Any]:
    """Launch Phantom Blade Zero (PBZ.exe) if not already running, optionally waiting for the UE4SS bridge."""
    status = get_process_status()
    if status.get("running"):
        return {
            "launched": False,
            "already_running": True,
            "processes": status.get("processes", []),
        }

    if not config.exe_path.is_file():
        raise ManagerError(f"Game executable not found: {config.exe_path}")

    creation_flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    proc = subprocess.Popen(
        [str(config.exe_path)],
        cwd=str(config.exe_path.parent),
        creationflags=creation_flags,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    bridge_ready = False
    waited = 0.0
    wait_limit = max(0.0, min(wait_for_bridge_sec, 60.0))
    if wait_limit > 0 and bridge is not None:
        start = time.monotonic()
        while time.monotonic() - start < wait_limit:
            snap = bridge.read_snapshot()
            if snap and snap.get("_snapshot_fresh"):
                bridge_ready = True
                break
            time.sleep(0.5)
        waited = round(time.monotonic() - start, 2)

    return {
        "launched": True,
        "already_running": False,
        "pid": proc.pid,
        "exe_path": str(config.exe_path),
        "waited_sec": waited,
        "bridge_live": bridge_ready,
    }


def close_game(force: bool = False) -> dict[str, Any]:
    """Close Phantom Blade Zero (PBZ.exe) cleanly (or forcefully when force=True)."""
    status = get_process_status()
    if not status.get("running"):
        return {"was_running": False, "closed": False, "message": "PBZ.exe is not running."}

    cmd = ["taskkill", "/IM", "PBZ.exe"]
    if force:
        cmd.append("/F")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=False)
    return {
        "was_running": True,
        "closed": proc.returncode == 0,
        "forced": force,
        "returncode": proc.returncode,
        "output": (proc.stdout or proc.stderr).strip(),
    }


def diagnose_crashes(config: PBZConfig, max_findings: int = 60) -> dict[str, Any]:
    """Inspect UE4SS crash dumps (.dmp) and scan UE4SS.log for errors, exceptions, and slow ticks."""
    dumps: list[dict[str, Any]] = []
    if config.ue4ss_dir.is_dir():
        for dmp in sorted(config.ue4ss_dir.glob("crash_*.dmp"), key=lambda p: p.stat().st_mtime, reverse=True):
            st = dmp.stat()
            dumps.append(
                {
                    "name": dmp.name,
                    "size_bytes": st.st_size,
                    "modified": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                    "path": str(dmp),
                }
            )

    findings: list[str] = []
    mod_issue_counts: Counter[str] = Counter()
    log_exists = config.ue4ss_log.is_file()
    total_lines = 0

    if log_exists:
        lines = config.ue4ss_log.read_text(encoding="utf-8", errors="replace").splitlines()
        total_lines = len(lines)
        for idx, line in enumerate(lines, start=1):
            if _ISSUE_RE.search(line):
                m = _MOD_TAG_RE.search(line)
                if m:
                    mod_issue_counts[m.group(1)] += 1
                findings.append(f"L{idx}: {line}")

    cap = max(1, min(max_findings, 200))
    return {
        "ue4ss_dir": str(config.ue4ss_dir),
        "crash_dump_count": len(dumps),
        "latest_crash_dumps": dumps[:10],
        "log_exists": log_exists,
        "log_total_lines": total_lines,
        "total_issue_lines": len(findings),
        "issues_by_mod": dict(mod_issue_counts.most_common()),
        "recent_findings": findings[-cap:],
    }
