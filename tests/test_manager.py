"""Tests for offline save backups, mod/config manager, launcher, and crash diagnostics."""

from __future__ import annotations

from pathlib import Path

import pytest

from pbz_mcp.config import PBZConfig
from pbz_mcp.manager import (
    ManagerError,
    backup_saves,
    diagnose_crashes,
    list_backups,
    list_mod_configs,
    read_mod_config,
    restore_backup,
    set_mod_enabled,
    update_mod_config,
)
from pbz_mcp.server import mcp


def make_test_config(tmp_path: Path) -> PBZConfig:
    game_dir = tmp_path / "PBZ"
    steam_dir = game_dir / "platform" / "steam"
    ue4ss_dir = steam_dir / "ue4ss"
    mods_dir = ue4ss_dir / "Mods"
    bridge_dir = mods_dir / "PBZMcpBridge"
    ipc_dir = bridge_dir / "ipc"
    saved_root = game_dir / "ProjectPBZ" / "Saved"
    saves_dir = saved_root / "SaveGames"

    ipc_dir.mkdir(parents=True)
    saves_dir.mkdir(parents=True)
    return PBZConfig(
        game_dir=game_dir,
        exe_path=steam_dir / "PBZ.exe",
        ue4ss_dir=ue4ss_dir,
        mods_dir=mods_dir,
        bridge_mod_dir=bridge_dir,
        ipc_dir=ipc_dir,
        ue4ss_log=ue4ss_dir / "UE4SS.log",
        saves_dir=saves_dir,
        saved_root=saved_root,
    )


def test_save_backup_and_restore_roundtrip(tmp_path: Path) -> None:
    cfg = make_test_config(tmp_path)
    (cfg.saved_root / "PBZLocalSetting.sav").write_bytes(b"settings-v1")
    (cfg.saves_dir / "slot0.sav").write_bytes(b"save-v1")

    b1 = backup_saves(cfg, label="before boss!")
    assert b1["file_count"] == 2
    assert "before-boss" in b1["name"]

    listed = list_backups(cfg)
    assert listed["count"] == 1
    assert listed["backups"][0]["name"] == b1["name"]

    # Mutate current save files
    (cfg.saves_dir / "slot0.sav").write_bytes(b"save-v2-corrupt")

    # Restore refused if game is running
    with pytest.raises(ManagerError, match="while PBZ.exe is running"):
        restore_backup(cfg, b1["name"], is_game_running_fn=lambda: True)

    # Restore succeeds when game is closed and creates safety backup
    res = restore_backup(cfg, b1["name"], create_safety_backup=True, is_game_running_fn=lambda: False)
    assert res["restored_files"] == 2
    assert res["safety_backup"] is not None
    assert (cfg.saves_dir / "slot0.sav").read_bytes() == b"save-v1"
    assert list_backups(cfg)["count"] == 2


def test_set_mod_enabled_both_mechanisms(tmp_path: Path) -> None:
    cfg = make_test_config(tmp_path)
    (cfg.mods_dir / "CustomMod").mkdir()
    (cfg.mods_dir / "BuiltInMod").mkdir()
    (cfg.mods_dir / "mods.txt").write_text("; comment\nBuiltInMod : 1\n", encoding="utf-8")

    # enabled.txt mechanism
    r1 = set_mod_enabled(cfg, "CustomMod", True, is_game_running_fn=lambda: False)
    assert r1["mechanism"] == "enabled.txt"
    assert r1["enabled"] is True
    assert (cfg.mods_dir / "CustomMod" / "enabled.txt").exists()

    r2 = set_mod_enabled(cfg, "CustomMod", False, is_game_running_fn=lambda: True)
    assert r2["changed"] is True
    assert r2["restart_required"] is True
    assert not (cfg.mods_dir / "CustomMod" / "enabled.txt").exists()

    # mods.txt mechanism
    r3 = set_mod_enabled(cfg, "BuiltInMod", False, is_game_running_fn=lambda: False)
    assert r3["mechanism"] == "mods.txt"
    assert r3["previous_enabled"] is True
    assert "BuiltInMod : 0" in (cfg.mods_dir / "mods.txt").read_text(encoding="utf-8")

    # Protected / invalid mod names
    with pytest.raises(ManagerError):
        set_mod_enabled(cfg, "shared", False)
    with pytest.raises(ManagerError):
        set_mod_enabled(cfg, "../escape", False)


def test_mod_config_list_read_update_and_path_guard(tmp_path: Path) -> None:
    cfg = make_test_config(tmp_path)
    (cfg.ue4ss_dir / "UE4SS-settings.ini").write_text("[General]\nConsoleEnabled=1\n", encoding="utf-8")
    mod_dir = cfg.mods_dir / "KairosFeel"
    mod_dir.mkdir()
    (mod_dir / "KairosFeel.json").write_text('{"strength": 1.0}', encoding="utf-8")

    listed = list_mod_configs(cfg)
    rels = {c["relative_path"] for c in listed["configs"]}
    assert "platform/steam/ue4ss/UE4SS-settings.ini" in rels
    assert "platform/steam/ue4ss/Mods/KairosFeel/KairosFeel.json" in rels

    read_res = read_mod_config(cfg, "platform/steam/ue4ss/Mods/KairosFeel/KairosFeel.json")
    assert '"strength": 1.0' in read_res["content"]

    upd = update_mod_config(cfg, "platform/steam/ue4ss/Mods/KairosFeel/KairosFeel.json", '{"strength": 1.5}')
    assert upd["backup_path"] is not None
    assert Path(upd["backup_path"]).read_text(encoding="utf-8") == '{"strength": 1.0}'
    assert (mod_dir / "KairosFeel.json").read_text(encoding="utf-8") == '{"strength": 1.5}'

    # Path traversal and unsafe extension blocked
    with pytest.raises(ManagerError, match="escapes game directory"):
        read_mod_config(cfg, "../../secret.txt")
    with pytest.raises(ManagerError, match="non-config extension"):
        update_mod_config(cfg, "platform/steam/PBZ.exe", "nope")


def test_diagnose_crashes(tmp_path: Path) -> None:
    cfg = make_test_config(tmp_path)
    (cfg.ue4ss_dir / "crash_2026_12_05_23_19_21.dmp").write_bytes(b"dumpdata")
    cfg.ue4ss_log.write_text(
        "[2026-12-05] Normal startup\n"
        "[2026-12-05] [Lua] [MapMarkers] slow tick 50.0 ms\n"
        "[2026-12-05] [Lua] [CustomMod] Error: attempt to index a nil value\n",
        encoding="utf-8",
    )

    diag = diagnose_crashes(cfg)
    assert diag["crash_dump_count"] == 1
    assert diag["total_issue_lines"] == 2
    assert diag["issues_by_mod"]["MapMarkers"] == 1
    assert diag["issues_by_mod"]["CustomMod"] == 1


def test_manager_tools_registered() -> None:
    tool_names = {t.name for t in mcp._tool_manager.list_tools()}
    expected = {
        "pbz_backup_saves",
        "pbz_list_backups",
        "pbz_restore_backup",
        "pbz_set_mod_enabled",
        "pbz_list_mod_configs",
        "pbz_read_mod_config",
        "pbz_update_mod_config",
        "pbz_launch_game",
        "pbz_close_game",
        "pbz_diagnose_crashes",
    }
    assert expected.issubset(tool_names)
