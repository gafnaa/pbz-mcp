"""Tests for the Phantom Blade Zero MCP server and UE4SS IPC bridge."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from pbz_mcp.bridge import BridgeError, PBZBridgeClient
from pbz_mcp.config import PBZConfig
from pbz_mcp.game_info import list_installed_mods, list_save_files, read_ue4ss_log
from pbz_mcp.server import mcp


def make_config(tmp_path: Path) -> PBZConfig:
    game_dir = tmp_path / "PBZ"
    platform_dir = game_dir / "platform" / "steam"
    ue4ss_dir = platform_dir / "ue4ss"
    mods_dir = ue4ss_dir / "Mods"
    bridge_dir = mods_dir / "PBZMcpBridge"
    ipc_dir = bridge_dir / "ipc"
    saved_root = game_dir / "ProjectPBZ" / "Saved"
    saves_dir = saved_root / "SaveGames"

    ipc_dir.mkdir(parents=True)
    saves_dir.mkdir(parents=True)
    return PBZConfig(
        game_dir=game_dir,
        exe_path=platform_dir / "PBZ.exe",
        ue4ss_dir=ue4ss_dir,
        mods_dir=mods_dir,
        bridge_mod_dir=bridge_dir,
        ipc_dir=ipc_dir,
        ue4ss_log=ue4ss_dir / "UE4SS.log",
        saves_dir=saves_dir,
        saved_root=saved_root,
        rpc_timeout_sec=1.5,
        stale_after_sec=5.0,
    )


def test_read_snapshot_and_freshness(tmp_path: Path) -> None:
    cfg = make_config(tmp_path)
    client = PBZBridgeClient(cfg)
    assert client.read_snapshot() is None

    state_payload = {
        "bridge_version": "0.1.0",
        "heartbeat": 42,
        "in_world": True,
        "health": {"current": 1800, "max": 2000, "ratio": 0.9},
    }
    client.state_file.write_text(json.dumps(state_payload), encoding="utf-8")

    snap = client.read_snapshot()
    assert snap is not None
    assert snap["heartbeat"] == 42
    assert snap["health"]["current"] == 1800
    assert snap["_snapshot_fresh"] is True


def test_rpc_roundtrip_success_and_error(tmp_path: Path) -> None:
    cfg = make_config(tmp_path)
    client = PBZBridgeClient(cfg)
    stop_event = threading.Event()

    def mock_ue4ss_loop() -> None:
        while not stop_event.is_set():
            if client.cmd_file.exists():
                req = json.loads(client.cmd_file.read_text(encoding="utf-8"))
                client.cmd_file.unlink(missing_ok=True)
                req_id = req["id"]
                op = req["op"]
                res_file = cfg.ipc_dir / f"res_{req_id}.json"
                if op == "ping":
                    resp = {"id": req_id, "ok": True, "result": {"in_world": True, "heartbeat": 7}}
                else:
                    resp = {"id": req_id, "ok": False, "error": f"unsupported op: {op}"}
                res_file.write_text(json.dumps(resp), encoding="utf-8")
            time.sleep(0.01)

    worker = threading.Thread(target=mock_ue4ss_loop, daemon=True)
    worker.start()
    try:
        out = client.call("ping")
        assert out["ok"] is True
        assert out["result"]["in_world"] is True
        assert out["latency_ms"] >= 0

        with pytest.raises(BridgeError, match="unsupported op: bogus"):
            client.call("bogus")
    finally:
        stop_event.set()
        worker.join(timeout=1.0)


def test_rpc_timeout_cleans_up_cmd_file(tmp_path: Path) -> None:
    cfg = make_config(tmp_path)
    client = PBZBridgeClient(cfg)
    with pytest.raises(BridgeError, match="Timed out"):
        client.call("ping", timeout=0.15)
    assert not client.cmd_file.exists()


def test_offline_helpers(tmp_path: Path) -> None:
    cfg = make_config(tmp_path)
    cfg.ue4ss_log.write_text(
        "line 1\n[Lua] [PBZMcpBridge] starting v0.1.0\nline 3\n",
        encoding="utf-8",
    )
    log_res = read_ue4ss_log(cfg, lines=10, contains="PBZMcpBridge")
    assert log_res["exists"] is True
    assert log_res["returned_lines"] == 1
    assert "starting v0.1.0" in log_res["lines"][0]

    (cfg.bridge_mod_dir / "enabled.txt").write_text("", encoding="utf-8")
    (cfg.bridge_mod_dir / "Scripts").mkdir(parents=True, exist_ok=True)
    (cfg.bridge_mod_dir / "Scripts" / "main.lua").write_text("-- main", encoding="utf-8")
    (cfg.mods_dir / "mods.txt").write_text("ConsoleEnablerMod : 1\n", encoding="utf-8")
    (cfg.mods_dir / "ConsoleEnablerMod").mkdir(exist_ok=True)

    mods_res = list_installed_mods(cfg)
    by_name = {m["name"]: m for m in mods_res["mods"]}
    assert by_name["PBZMcpBridge"]["enabled"] is True
    assert by_name["PBZMcpBridge"]["has_lua_main"] is True
    assert by_name["ConsoleEnablerMod"]["enabled"] is True

    (cfg.saves_dir / "slot1.sav").write_bytes(b"savebytes")
    saves_res = list_save_files(cfg)
    assert saves_res["count"] == 1
    assert saves_res["files"][0]["name"] == "slot1.sav"


def test_mcp_tools_registered() -> None:
    tool_names = {t.name for t in mcp._tool_manager.list_tools()}
    expected = {
        "pbz_status",
        "pbz_ping",
        "pbz_get_state",
        "pbz_get_attributes",
        "pbz_get_nearby_actors",
        "pbz_find_objects",
        "pbz_inspect_object",
        "pbz_get_item_info",
        "pbz_get_combat_log",
        "pbz_exec_console_command",
        "pbz_set_time_dilation",
        "pbz_teleport_player",
        "pbz_read_ue4ss_log",
        "pbz_list_mods",
        "pbz_list_saves",
    }
    assert expected.issubset(tool_names)
