"""Safe Nexus/archive mod auditor and installer for Phantom Blade Zero."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from .config import PBZConfig
from .game_info import get_process_status

LOADER_DLL_NAMES = {"dwmapi.dll", "hid.dll", "version.dll", "dxgi.dll", "ue4ss.dll"}
LOADER_PROTECTED_PREFIXES = (
    "platform/steam/ue4ss/ue4ss_signatures/",
    "platform/steam/ue4ss/ue4ss_sdk_backends/",
    "platform/steam/ue4ss/mods/shared/",
)
LOADER_PROTECTED_FILES = {
    "platform/steam/ue4ss/ue4ss.dll",
    "platform/steam/ue4ss/ue4ss-settings.ini",
    "platform/steam/ue4ss/membervariablelayout.ini",
    "platform/steam/ue4ss/license",
    "platform/steam/dwmapi.dll",
    "platform/steam/hid.dll",
    "platform/steam/version.dll",
    "platform/steam/dxgi.dll",
}

_JS_PATH_RE = re.compile(rb"[A-Za-z0-9_/\.-]+\.js\b")
_MINIMAL_MODS_INI = """[Loader]
Enabled=1
Version=1

[Mods]
"""


class ModInstallerError(RuntimeError):
    """Raised when a mod archive fails safety checks or cannot be installed."""


def _is_running_default() -> bool:
    return bool(get_process_status().get("running"))


def _normalize_zip_entry(raw_name: str) -> PurePosixPath:
    cleaned = raw_name.replace("\\", "/")
    p = PurePosixPath(cleaned)
    if p.is_absolute() or ".." in p.parts or any(part.endswith(":") for part in p.parts):
        raise ModInstallerError(f"Unsafe path in archive (zip-slip blocked): {raw_name!r}")
    return p


def _is_loader_protected(rel_dest_posix: str) -> bool:
    low = rel_dest_posix.lower()
    if low in LOADER_PROTECTED_FILES:
        return True
    if any(low.startswith(pref) for pref in LOADER_PROTECTED_PREFIXES):
        return True
    name = PurePosixPath(low).name
    if name in LOADER_DLL_NAMES and ("platform/steam/" in low or "/" not in low):
        return True
    return False


def _scan_pak_for_js(data: bytes) -> list[str]:
    """Scan raw .pak bytes for embedded JavaScript file overrides."""
    found: list[str] = []
    seen: set[str] = set()
    for match in _JS_PATH_RE.finditer(data):
        token = match.group(0).decode("ascii", errors="ignore")
        low = token.lower()
        # Filter noise; keep meaningful script names or paths
        if len(token) < 4 or low in seen:
            continue
        seen.add(low)
        found.append(token)
        if len(found) >= 12:
            break
    return found


def _plan_archive_mapping(entries: list[PurePosixPath]) -> tuple[dict[str, str], set[str], set[str]]:
    """Map archive relative paths to normalized PBZ game-root relative paths.

    Returns (mapping[archive_posix -> dest_posix], detected_types, mod_names).
    """
    mapping: dict[str, str] = {}
    detected_types: set[str] = set()
    mod_names: set[str] = set()

    # Detect flat UE4SS mod folders: <ModName>/Scripts/main.lua
    flat_ue4ss_roots: set[str] = set()
    for p in entries:
        parts = p.parts
        if len(parts) >= 3 and parts[1].lower() == "scripts" and parts[2].lower() == "main.lua":
            if parts[0].lower() not in {"platform", "projectpbz", "engine"}:
                flat_ue4ss_roots.add(parts[0])
                detected_types.add("ue4ss_flat")
                mod_names.add(parts[0])

    # Detect flat PAK bundles at archive root: foo_P.pak / .ucas / .utoc
    for p in entries:
        parts = p.parts
        low_full = p.as_posix().lower()
        src = p.as_posix()

        if parts[0].lower() in {"platform", "projectpbz", "engine", "bastionconfig"}:
            dest = src
            if low_full.startswith("platform/steam/ue4ss/mods/") and len(parts) >= 5:
                mname = parts[4]
                if mname.lower() != "shared":
                    detected_types.add("ue4ss")
                    mod_names.add(mname)
            elif low_full.startswith("projectpbz/content/javascript/pbzmodsmenu/mods/") and len(parts) >= 6:
                detected_types.add("modsmenu_js")
                mod_names.add(parts[5])
            elif low_full.startswith("projectpbz/pbzmodloader/mods/") and len(parts) >= 4:
                detected_types.add("modloader_js")
                mod_names.add(parts[3])
            elif low_full.startswith("projectpbz/content/paks/"):
                detected_types.add("pak")
            mapping[src] = dest
        elif parts[0] in flat_ue4ss_roots:
            mapping[src] = f"platform/steam/ue4ss/Mods/{src}"
        elif len(parts) == 1 and p.suffix.lower() in {".pak", ".ucas", ".utoc"}:
            detected_types.add("pak_flat")
            mod_names.add(p.stem)
            mapping[src] = f"ProjectPBZ/Content/Paks/~mods/{p.name}"
        else:
            # Skip loose root README/LICENSE/CHANGELOG docs or alternate DLL backup folders
            continue

    return mapping, detected_types, mod_names


def audit_mod_zip(config: PBZConfig, zip_path: str) -> dict[str, Any]:
    """Audit a Phantom Blade Zero mod ZIP archive before installing (read-only)."""
    zpath = Path(zip_path)
    if not zpath.is_file():
        raise ModInstallerError(f"ZIP archive not found: {zip_path}")
    if not zipfile.is_zipfile(zpath):
        raise ModInstallerError(f"Not a valid ZIP archive: {zip_path}")

    issues: list[dict[str, Any]] = []
    file_entries: list[PurePosixPath] = []
    pak_js_hits: dict[str, list[str]] = {}
    ts_files: list[str] = []
    js_main_dirs: set[str] = set()

    with zipfile.ZipFile(zpath, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            p = _normalize_zip_entry(info.filename)
            file_entries.append(p)
            low = p.as_posix().lower()
            if low.endswith(".pak"):
                raw = zf.read(info)
                js_hits = _scan_pak_for_js(raw)
                if js_hits:
                    pak_js_hits[p.as_posix()] = js_hits
            elif low.endswith(".ts") and not low.endswith(".d.ts"):
                ts_files.append(p.as_posix())
            elif p.name.lower() == "main.js":
                js_main_dirs.add(p.parent.as_posix().lower())

    mapping, detected_types, mod_names = _plan_archive_mapping(file_entries)

    # Check 1: .pak JavaScript overrides (causes {ButtonText} on title screen without CPP Bypass)
    for pak_file, scripts in pak_js_hits.items():
        issues.append(
            {
                "severity": "high",
                "code": "pak_js_override",
                "file": pak_file,
                "scripts": scripts,
                "message": (
                    f"PAK '{pak_file}' contains JavaScript override(s) ({', '.join(scripts[:4])}). "
                    "Without CPP Bypass matching your exact PBZ.exe build, script-replacing PAKs break "
                    "title screen UI ({ButtonText})."
                ),
            }
        )

    # Check 2: Core loader / UE4SS file overwrites
    loader_files: list[str] = []
    for src, dest in mapping.items():
        if _is_loader_protected(dest):
            loader_files.append(dest)
    if loader_files:
        issues.append(
            {
                "severity": "medium",
                "code": "loader_files_bundled",
                "file": loader_files[0],
                "files": loader_files,
                "message": (
                    f"Archive bundles {len(loader_files)} core loader/UE4SS file(s) "
                    f"(e.g. {loader_files[0]}). install_mod_zip skips these by default to protect "
                    "your working UE4SS and PBZModsMenu installation."
                ),
            }
        )

    # Check 3: TypeScript-only PBZModLoader mods (need PBZModLoader compiler)
    if ts_files and not js_main_dirs:
        issues.append(
            {
                "severity": "medium",
                "code": "typescript_only_mod",
                "file": ts_files[0],
                "message": (
                    "Archive contains TypeScript (.ts) without compiled main.js; requires PBZModLoader "
                    "compiler rather than PBZModsMenu alone."
                ),
            }
        )

    # Check 4: UE4SS mods missing enabled.txt (auto-fixed during install)
    ue4ss_mods_present: set[str] = set()
    ue4ss_mods_with_enabled: set[str] = set()
    for dest in mapping.values():
        parts = PurePosixPath(dest).parts
        if len(parts) >= 5 and "/".join(p.lower() for p in parts[:4]) == "platform/steam/ue4ss/mods":
            mname = parts[4]
            if mname.lower() == "shared":
                continue
            ue4ss_mods_present.add(mname)
            if len(parts) == 6 and parts[5].lower() == "enabled.txt":
                ue4ss_mods_with_enabled.add(mname)

    missing_enabled = sorted(ue4ss_mods_present - ue4ss_mods_with_enabled)
    for mname in missing_enabled:
        issues.append(
            {
                "severity": "info",
                "code": "missing_enabled_txt",
                "file": f"platform/steam/ue4ss/Mods/{mname}/enabled.txt",
                "message": f"UE4SS mod '{mname}' has no enabled.txt; install_mod_zip will create it automatically.",
            }
        )

    # Check 5: Unrecognized archive layout
    if not mapping:
        issues.append(
            {
                "severity": "high",
                "code": "unrecognized_layout",
                "file": zpath.name,
                "message": "Could not detect any UE4SS, PBZModsMenu, PBZModLoader, or PAK mod files in this archive.",
            }
        )

    has_high = any(i["severity"] == "high" for i in issues)
    has_medium = any(i["severity"] == "medium" for i in issues)
    verdict = "blocked" if has_high else ("caution" if has_medium else "safe")

    return {
        "zip_path": str(zpath),
        "archive_name": zpath.name,
        "total_archive_files": len(file_entries),
        "installable_files": len(mapping),
        "skipped_loader_files_by_default": len(loader_files),
        "detected_types": sorted(detected_types),
        "mod_names": sorted(mod_names),
        "verdict": verdict,
        "safe_to_install": not has_high,
        "issues": issues,
        "planned_destinations_sample": sorted(mapping.values())[:25],
    }


def install_mod_zip(
    config: PBZConfig,
    zip_path: str,
    allow_unsafe_pak_js: bool = False,
    overwrite_loader_files: bool = False,
    auto_enable_ue4ss: bool = True,
    is_game_running_fn: Callable[[], bool] = _is_running_default,
) -> dict[str, Any]:
    """Safely audit and install a Phantom Blade Zero mod ZIP into the correct target folders."""
    if is_game_running_fn():
        raise ModInstallerError("Cannot install mods while PBZ.exe is running. Close Phantom Blade Zero first.")

    audit = audit_mod_zip(config, zip_path)
    high_issues = [i for i in audit["issues"] if i["severity"] == "high"]

    for issue in high_issues:
        if issue["code"] == "pak_js_override" and allow_unsafe_pak_js:
            continue
        raise ModInstallerError(f"Installation blocked ({issue['code']}): {issue['message']}")

    zpath = Path(zip_path)
    game_root = config.game_dir.resolve()
    extracted: list[str] = []
    skipped_loader: list[str] = []
    ue4ss_installed_mods: set[str] = set()
    installed_modloader_js = False
    installed_any_js = False

    with zipfile.ZipFile(zpath, "r") as zf:
        file_entries = [_normalize_zip_entry(i.filename) for i in zf.infolist() if not i.is_dir()]
        mapping, _, _ = _plan_archive_mapping(file_entries)

        # Build lookup from normalized posix path -> ZipInfo
        by_posix = {_normalize_zip_entry(i.filename).as_posix(): i for i in zf.infolist() if not i.is_dir()}

        for src_posix, dest_posix in mapping.items():
            if not overwrite_loader_files and _is_loader_protected(dest_posix):
                skipped_loader.append(dest_posix)
                continue

            dest_path = (game_root / Path(*PurePosixPath(dest_posix).parts)).resolve()
            if not dest_path.is_relative_to(game_root):
                raise ModInstallerError(f"Destination escapes game directory: {dest_posix}")

            dest_path.parent.mkdir(parents=True, exist_ok=True)
            dest_path.write_bytes(zf.read(by_posix[src_posix]))
            extracted.append(dest_posix)

            parts = PurePosixPath(dest_posix).parts
            low_dest = dest_posix.lower()
            if len(parts) >= 5 and "/".join(p.lower() for p in parts[:4]) == "platform/steam/ue4ss/mods":
                if parts[4].lower() != "shared":
                    ue4ss_installed_mods.add(parts[4])
            if low_dest.startswith("projectpbz/pbzmodloader/mods/"):
                installed_modloader_js = True
                installed_any_js = True
            elif low_dest.startswith("projectpbz/content/javascript/pbzmodsmenu/mods/"):
                installed_any_js = True

    # Auto-create enabled.txt for UE4SS Lua mods
    enabled_created: list[str] = []
    if auto_enable_ue4ss:
        for mname in sorted(ue4ss_installed_mods):
            mod_dir = config.mods_dir / mname
            main_lua = mod_dir / "Scripts" / "main.lua"
            enabled_txt = mod_dir / "enabled.txt"
            if main_lua.is_file() and not enabled_txt.exists():
                enabled_txt.write_text("", encoding="utf-8")
                enabled_created.append(mname)

    # Ensure minimal mods.ini exists when PBZModLoader JS mods are installed so PBZModsMenu discovers them
    created_mods_ini = False
    if installed_modloader_js:
        mods_ini = config.game_dir / "ProjectPBZ" / "PBZModLoader" / "mods.ini"
        if not mods_ini.exists():
            mods_ini.parent.mkdir(parents=True, exist_ok=True)
            mods_ini.write_text(_MINIMAL_MODS_INI, encoding="utf-8")
            created_mods_ini = True

    # Clear stale PBZModsMenu discovered.txt cache if JS mods were added
    if installed_any_js:
        disc = config.game_dir / "ProjectPBZ" / "Content" / "JavaScript" / "PBZModsMenu" / "discovered.txt"
        disc.unlink(missing_ok=True)

    return {
        "installed": True,
        "archive_name": zpath.name,
        "verdict": audit["verdict"],
        "mod_names": audit["mod_names"],
        "extracted_count": len(extracted),
        "skipped_loader_count": len(skipped_loader),
        "skipped_loader_files": skipped_loader,
        "auto_enabled_ue4ss_mods": enabled_created,
        "created_mods_ini": created_mods_ini,
        "extracted_sample": extracted[:25],
    }
