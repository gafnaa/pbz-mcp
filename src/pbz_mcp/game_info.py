"""Offline / OS-level inspection utilities for Phantom Blade Zero."""

from __future__ import annotations

import csv
import datetime as dt
import io
import subprocess
from pathlib import Path
from typing import Any

from .config import PBZConfig


def get_process_status() -> dict[str, Any]:
    """Check whether PBZ.exe is currently running on Windows."""
    try:
        proc = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq PBZ.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        stdout = proc.stdout.strip()
        if not stdout or "PBZ.exe" not in stdout:
            return {"running": False, "processes": []}

        processes = []
        for row in csv.reader(io.StringIO(stdout)):
            if len(row) >= 5 and row[0].lower() == "pbz.exe":
                processes.append(
                    {
                        "name": row[0],
                        "pid": int(row[1]) if row[1].isdigit() else row[1],
                        "session_name": row[2],
                        "memory": row[4],
                    }
                )
        return {"running": bool(processes), "processes": processes}
    except Exception as exc:
        return {"running": False, "error": str(exc), "processes": []}


def read_ue4ss_log(config: PBZConfig, lines: int = 80, contains: str | None = None) -> dict[str, Any]:
    """Read the tail of UE4SS.log with optional case-insensitive substring filter."""
    log_path = config.ue4ss_log
    if not log_path.exists():
        return {"exists": False, "path": str(log_path), "lines": []}

    raw_lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    if contains:
        needle = contains.lower()
        filtered = [ln for ln in raw_lines if needle in ln.lower()]
    else:
        filtered = raw_lines

    limit = max(1, min(lines, 500))
    tail = filtered[-limit:]
    stat = log_path.stat()
    return {
        "exists": True,
        "path": str(log_path),
        "size_bytes": stat.st_size,
        "modified": dt.datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        "total_matched_lines": len(filtered),
        "returned_lines": len(tail),
        "lines": tail,
    }


def list_installed_mods(config: PBZConfig) -> dict[str, Any]:
    """List installed UE4SS mods and their enabled status."""
    mods_dir = config.mods_dir
    if not mods_dir.exists():
        return {"exists": False, "mods_dir": str(mods_dir), "mods": []}

    mods_txt_flags: dict[str, bool] = {}
    mods_txt = mods_dir / "mods.txt"
    if mods_txt.exists():
        for line in mods_txt.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith(";"):
                continue
            if ":" in stripped:
                name, val = stripped.split(":", 1)
                mods_txt_flags[name.strip()] = val.strip() == "1"

    mods = []
    for entry in sorted(mods_dir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir() or entry.name.lower() == "shared":
            continue
        has_enabled_txt = (entry / "enabled.txt").exists()
        in_mods_txt = entry.name in mods_txt_flags
        enabled = mods_txt_flags[entry.name] if in_mods_txt else has_enabled_txt
        has_main_lua = (entry / "Scripts" / "main.lua").exists()
        mods.append(
            {
                "name": entry.name,
                "enabled": enabled,
                "source": "mods.txt" if in_mods_txt else ("enabled.txt" if has_enabled_txt else "disabled"),
                "has_lua_main": has_main_lua,
                "path": str(entry),
            }
        )

    return {
        "exists": True,
        "mods_dir": str(mods_dir),
        "count": len(mods),
        "mods": mods,
    }


def list_save_files(config: PBZConfig) -> dict[str, Any]:
    """List Phantom Blade Zero save files in ProjectPBZ\\Saved."""
    results: list[dict[str, Any]] = []
    search_dirs: list[Path] = []
    if config.saves_dir.exists():
        search_dirs.append(config.saves_dir)
    if config.saved_root.exists():
        for p in sorted(config.saved_root.glob("*.sav")):
            st = p.stat()
            results.append(
                {
                    "name": p.name,
                    "scope": "settings",
                    "size_bytes": st.st_size,
                    "modified": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                    "path": str(p),
                }
            )

    for sdir in search_dirs:
        for p in sorted(sdir.rglob("*")):
            if p.is_file():
                st = p.stat()
                results.append(
                    {
                        "name": str(p.relative_to(sdir)),
                        "scope": "savegame",
                        "size_bytes": st.st_size,
                        "modified": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                        "path": str(p),
                    }
                )

    return {
        "saved_root": str(config.saved_root),
        "saves_dir": str(config.saves_dir),
        "count": len(results),
        "files": results,
    }
