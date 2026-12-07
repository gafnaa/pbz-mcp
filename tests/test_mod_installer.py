"""Tests for the safe mod ZIP auditor and installer."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from pbz_mcp.config import PBZConfig
from pbz_mcp.mod_installer import ModInstallerError, audit_mod_zip, install_mod_zip
from pbz_mcp.server import mcp


def _make_cfg(tmp_path: Path) -> PBZConfig:
    game_dir = tmp_path / "PBZ"
    steam_dir = game_dir / "platform" / "steam"
    ue4ss_dir = steam_dir / "ue4ss"
    mods_dir = ue4ss_dir / "Mods"
    bridge_dir = mods_dir / "PBZMcpBridge"
    (bridge_dir / "ipc").mkdir(parents=True)
    (game_dir / "ProjectPBZ" / "Saved" / "SaveGames").mkdir(parents=True)
    return PBZConfig(
        game_dir=game_dir,
        exe_path=steam_dir / "PBZ.exe",
        ue4ss_dir=ue4ss_dir,
        mods_dir=mods_dir,
        bridge_mod_dir=bridge_dir,
        ipc_dir=bridge_dir / "ipc",
        ue4ss_log=ue4ss_dir / "UE4SS.log",
        saves_dir=game_dir / "ProjectPBZ" / "Saved" / "SaveGames",
        saved_root=game_dir / "ProjectPBZ" / "Saved",
    )


def _create_zip(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return path


def test_audit_and_install_flat_ue4ss_mod_auto_enables(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    zpath = _create_zip(
        tmp_path / "FlatLuaMod.zip",
        {
            "CoolMod/Scripts/main.lua": b"print('hi')",
            "CoolMod/README.txt": b"readme",
        },
    )

    audit = audit_mod_zip(cfg, str(zpath))
    assert audit["verdict"] == "safe"
    assert audit["safe_to_install"] is True
    assert "ue4ss_flat" in audit["detected_types"]
    assert any(i["code"] == "missing_enabled_txt" for i in audit["issues"])

    res = install_mod_zip(cfg, str(zpath), is_game_running_fn=lambda: False)
    assert res["installed"] is True
    assert "CoolMod" in res["auto_enabled_ue4ss_mods"]
    assert (cfg.mods_dir / "CoolMod" / "Scripts" / "main.lua").is_file()
    assert (cfg.mods_dir / "CoolMod" / "enabled.txt").is_file()


def test_audit_blocks_pak_with_js_override(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    zpath = _create_zip(
        tmp_path / "BadPak.zip",
        {
            "zBadTeleport_P.pak": b"\x00\x00ProjectPBZ/Content/JavaScript/UI/Widget/Map.js\x00",
            "zBadTeleport_P.ucas": b"\x00",
            "zBadTeleport_P.utoc": b"\x00",
        },
    )

    audit = audit_mod_zip(cfg, str(zpath))
    assert audit["verdict"] == "blocked"
    assert audit["safe_to_install"] is False
    assert any(i["code"] == "pak_js_override" for i in audit["issues"])

    with pytest.raises(ModInstallerError, match="pak_js_override"):
        install_mod_zip(cfg, str(zpath), is_game_running_fn=lambda: False)

    # Explicit override installs into ~mods
    res = install_mod_zip(cfg, str(zpath), allow_unsafe_pak_js=True, is_game_running_fn=lambda: False)
    assert res["installed"] is True
    assert (cfg.game_dir / "ProjectPBZ" / "Content" / "Paks" / "~mods" / "zBadTeleport_P.pak").is_file()


def test_install_skips_bundled_loader_files_by_default(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    existing_dwmapi = cfg.exe_path.parent / "dwmapi.dll"
    existing_dwmapi.write_bytes(b"working-ue4ss-dwmapi")

    zpath = _create_zip(
        tmp_path / "BundledLoaderMod.zip",
        {
            "platform/steam/dwmapi.dll": b"bundled-dwmapi",
            "platform/steam/ue4ss/UE4SS.dll": b"bundled-ue4ss",
            "platform/steam/ue4ss/Mods/ExtraSlots/Scripts/main.lua": b"-- lua",
            "platform/steam/ue4ss/Mods/ExtraSlots/enabled.txt": b"",
            "ProjectPBZ/PBZModLoader/mods/extra-slots/main.js": b"console.log('ok');",
        },
    )

    audit = audit_mod_zip(cfg, str(zpath))
    assert audit["verdict"] == "caution"
    assert audit["safe_to_install"] is True
    assert any(i["code"] == "loader_files_bundled" for i in audit["issues"])

    res = install_mod_zip(cfg, str(zpath), is_game_running_fn=lambda: False)
    assert res["skipped_loader_count"] == 2
    assert existing_dwmapi.read_bytes() == b"working-ue4ss-dwmapi"
    assert (cfg.mods_dir / "ExtraSlots" / "Scripts" / "main.lua").is_file()
    assert (cfg.game_dir / "ProjectPBZ" / "PBZModLoader" / "mods" / "extra-slots" / "main.js").is_file()
    assert res["created_mods_ini"] is True


def test_install_blocks_when_game_running_and_blocks_zip_slip(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    zpath = _create_zip(tmp_path / "Safe.zip", {"ModA/Scripts/main.lua": b"-- ok"})
    with pytest.raises(ModInstallerError, match="while PBZ.exe is running"):
        install_mod_zip(cfg, str(zpath), is_game_running_fn=lambda: True)

    slip_zip = _create_zip(tmp_path / "Slip.zip", {"../../evil.txt": b"pwned"})
    with pytest.raises(ModInstallerError, match="zip-slip"):
        audit_mod_zip(cfg, str(slip_zip))


def test_mod_installer_tools_registered() -> None:
    tool_names = {t.name for t in mcp._tool_manager.list_tools()}
    assert {"pbz_audit_mod_zip", "pbz_install_mod_zip"}.issubset(tool_names)
