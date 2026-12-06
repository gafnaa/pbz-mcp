"""Tests for the Phantom Blade Zero weapon catalog and collectible tracker."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from pbz_mcp.catalog import (
    WEAPON_CATALOG,
    diff_owned_weapons,
    load_map_collectibles,
    search_collectibles,
    search_weapon_catalog,
)
from pbz_mcp.server import mcp

SAMPLE_DATA_LUA = """-- synthetic PBZMapMarkers data.lua
return {
materials = {{"PangZhen","PBZ_Pangzhen_WP-BP_Rubbish_C_1",100,200,0,"Weapon_Material_08:2","b",{}},{"XiGu","PBZ_Xigu_WP-BP_Chest_C_2",1000,2000,50,"Weapon_Material_22:1","c",{}}},
treasures = {{"PangZhen","PBZ_Pangzhen_WP-BP_Chest_C_3",120,210,10,"T_06001:1","c",{}}},
letters = {{"FuJiZhiLin","PBZ_Fujizhilin_WP-BP_Rubbish_C_4",-500,300,0,"R_02002:1","b",{}}},
}
"""


def test_weapon_catalog_filtering() -> None:
    all_res = search_weapon_catalog()
    assert all_res["total_catalog_size"] == len(WEAPON_CATALOG)
    assert all_res["primary_count"] > 20
    assert all_res["phantom_edge_count"] >= 20

    dual = search_weapon_catalog(slot_type="primary", archetype="Dual-Wield")
    assert dual["matched_count"] >= 5
    assert all(w["archetype"] == "Dual-Wield" for w in dual["weapons"])

    grapple = search_weapon_catalog(query="grapple")
    assert any(w["name"] == "Hunter's Chain Sickle" for w in grapple["weapons"])


def test_diff_owned_weapons() -> None:
    diff = diff_owned_weapons(["Sanguine", "Dread Axe", "Fiend Saws", "Some_Random_Material"])
    owned_names = {w["name"] for w in diff["owned"]}
    missing_names = {w["name"] for w in diff["missing"]}
    assert {"Sanguine", "Dread Axe", "Fiend Saws"}.issubset(owned_names)
    assert "Tiger Cannon" in missing_names
    assert diff["owned_matched_count"] + diff["missing_count"] == diff["catalog_total"]


def test_collectibles_parser_and_distance_sort(tmp_path: Path) -> None:
    data_lua = tmp_path / "data.lua"
    data_lua.write_text(SAMPLE_DATA_LUA, encoding="utf-8")

    entries = load_map_collectibles(data_lua)
    assert len(entries) == 4

    pangzhen = search_collectibles(data_lua, map_name="pangzhen", near=(115.0, 205.0, 5.0))
    assert pangzhen["available"] is True
    assert pangzhen["matched_count"] == 2
    # Treasure at (120, 210, 10) is closer to (115, 205, 5) than material at (100, 200, 0)
    assert pangzhen["items"][0]["category"] == "treasures"
    assert pangzhen["items"][0]["container"] == "chest"
    assert pangzhen["items"][0]["distance"] < pangzhen["items"][1]["distance"]

    chests = search_collectibles(data_lua, query="chest")
    assert chests["matched_count"] == 2


def test_collectibles_missing_file(tmp_path: Path) -> None:
    res = search_collectibles(tmp_path / "nonexistent.lua")
    assert res["available"] is False
    assert res["items"] == []


def test_tracker_tools_registered() -> None:
    tool_names = {t.name for t in mcp._tool_manager.list_tools()}
    for name in ("pbz_weapon_catalog", "pbz_get_inventory", "pbz_check_items_owned", "pbz_find_collectibles"):
        assert name in tool_names


def test_get_inventory_catalog_diff_via_mock_bridge(tmp_path: Path, monkeypatch) -> None:
    from pbz_mcp import server as srv
    from pbz_mcp.bridge import PBZBridgeClient
    from pbz_mcp.config import PBZConfig

    ipc_dir = tmp_path / "ipc"
    ipc_dir.mkdir()
    cfg = PBZConfig(
        game_dir=tmp_path,
        exe_path=tmp_path / "PBZ.exe",
        ue4ss_dir=tmp_path / "ue4ss",
        mods_dir=tmp_path / "ue4ss" / "Mods",
        bridge_mod_dir=tmp_path / "ue4ss" / "Mods" / "PBZMcpBridge",
        ipc_dir=ipc_dir,
        ue4ss_log=tmp_path / "UE4SS.log",
        saves_dir=tmp_path / "SaveGames",
        saved_root=tmp_path / "Saved",
        rpc_timeout_sec=2.0,
    )
    mock_client = PBZBridgeClient(cfg)
    monkeypatch.setattr(srv, "bridge", mock_client)

    stop = threading.Event()

    def worker() -> None:
        while not stop.is_set():
            if mock_client.cmd_file.exists():
                req = json.loads(mock_client.cmd_file.read_text(encoding="utf-8"))
                mock_client.cmd_file.unlink(missing_ok=True)
                res_file = ipc_dir / f"res_{req['id']}.json"
                resp = {
                    "id": req["id"],
                    "ok": True,
                    "result": {
                        "in_world": True,
                        "equipped_accessories": [],
                        "containers": {
                            "Weapons": {
                                "total": 2,
                                "returned": 2,
                                "items": [
                                    {"id": "WP_Sanguine", "name": "Sanguine", "count": 1},
                                    {"id": "PE_TigerCannon", "name": "Tiger Cannon", "count": 1},
                                ],
                            }
                        },
                    },
                }
                res_file.write_text(json.dumps(resp), encoding="utf-8")
            time.sleep(0.01)

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    try:
        out = srv.pbz_get_inventory(compare_weapon_catalog=True)
        assert out["source"] == "live"
        owned = {w["name"] for w in out["weapon_catalog_diff"]["owned"]}
        assert "Sanguine" in owned
        assert "Tiger Cannon" in owned
        assert out["weapon_catalog_diff"]["missing_count"] == len(WEAPON_CATALOG) - 2
        # Live unfiltered call should also auto-populate inventory_cache.json
        assert mock_client.inventory_cache_file.exists()
    finally:
        stop.set()
        t.join(timeout=1.0)

    # Now with bridge stopped (offline), pbz_get_inventory & pbz_check_items_owned should serve from cache!
    cached_out = srv.pbz_get_inventory(filter_text="tiger", compare_weapon_catalog=True)
    assert cached_out["source"] == "cache"
    assert cached_out["cached"] is True
    assert cached_out["result"]["containers"]["Weapons"]["returned"] == 1
    assert cached_out["result"]["containers"]["Weapons"]["items"][0]["name"] == "Tiger Cannon"
    # Weapon catalog diff should still reflect full cached inventory (2 owned)
    assert cached_out["weapon_catalog_diff"]["owned_matched_count"] == 2

    check_out = srv.pbz_check_items_owned(["WP_Sanguine", "PE_Missing"])
    assert check_out["source"] == "cache"
    assert check_out["result"]["owned_count"] == 1
    assert check_out["result"]["missing"] == ["PE_Missing"]
