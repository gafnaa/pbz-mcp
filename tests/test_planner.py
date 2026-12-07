"""Tests for equipped loadout summary and upgrade material planner."""

from __future__ import annotations

from pathlib import Path

from pbz_mcp.planner import build_loadout_summary, classify_material_id, plan_upgrade_materials
from pbz_mcp.server import mcp

SAMPLE_DATA_LUA = """return {
materials = {{"HouJie","PBZ_Houjie_1",100,200,0,"Weapon_Material_08:3","b",{}},{"PangZhen","PBZ_Pangzhen_2",500,600,0,"Weapon_Material_08:2|Ac_Material_1:1","c",{}},{"XiGu","PBZ_Xigu_3",1000,1000,0,"Medi_Material_2:1","b",{}}},
talismans = {{"XiMeng","PBZ_Ximeng_4",120,210,10,"Return_Weapon_1:2","b",{}}},
}
"""


def test_classify_material_id() -> None:
    assert classify_material_id("Weapon_Material_02") == "weapon_metal"
    assert classify_material_id("Weapon_Material_09") == "weapon_metal"
    assert classify_material_id("Weapon_Material_14") == "weapon_special"
    assert classify_material_id("Ac_Material_4") == "accessory"
    assert classify_material_id("Medi_Material_3") == "medicine"
    assert classify_material_id("Return_Weapon_1") == "reforge"
    assert classify_material_id("Return_ShaqiWeapon_1") == "reforge"
    assert classify_material_id("Item_Traversing") == "utility"
    assert classify_material_id("Random_Quest_Key") is None


def test_build_loadout_summary() -> None:
    payload = {
        "level_name": "PBZ_Xigu_WP",
        "ng_cycle": 1,
        "equipped_accessories": [
            {"slot": 0, "id": "AC_Shachi", "name": "Sha-Chi Bead"},
        ],
        "loadout": {
            "equipped_primary": [{"slot": 0, "id": "Tang"}, {"slot": 1, "id": "Long"}],
            "equipped_phantom_edges": [{"slot": 0, "id": "TigerCannon"}],
            "equipped_accessories": [{"slot": 0, "id": "AC_Shachi", "name": "Sha-Chi Bead"}],
        },
        "containers": {
            "MainWeaponInfos": {
                "items": [
                    {"id": "Tang", "name": "Tang", "level": 10, "soul_tempered": True},
                    {"id": "Long", "name": "Long", "level": 8, "soul_tempered": True},
                ]
            },
            "ShaqiWeaponInfos": {
                "items": [
                    {"id": "TigerCannon", "name": "TigerCannon", "level": 7, "soul_tempered": False},
                ]
            },
            "Accessories": {
                "items": [
                    {"id": "AC_Shachi", "name": "Sha-Chi Bead", "level": 3},
                ]
            },
            "MedicineInfos": {
                "items": [
                    {"id": "Hulu", "name": "Hulu", "level": 6},
                    {"id": "NingFengDan", "name": "NingFengDan", "level": 2},
                ]
            },
        },
    }

    summary = build_loadout_summary(payload)
    assert summary["equipped_primary_count"] == 2
    assert summary["equipped_primary"][0]["name"] == "Infernal Rouge"
    assert summary["equipped_primary"][0]["level"] == 10
    assert summary["equipped_primary"][1]["name"] == "Blazing Edge"
    assert summary["equipped_phantom_edges"][0]["name"] == "Tiger Cannon"
    assert summary["equipped_accessories"][0]["level"] == 3
    assert summary["gourd"] is not None and summary["gourd"]["level"] == 6
    assert summary["medicines_count"] == 2


def test_plan_upgrade_materials_with_map_spots_and_distance(tmp_path: Path) -> None:
    data_lua = tmp_path / "data.lua"
    data_lua.write_text(SAMPLE_DATA_LUA, encoding="utf-8")

    payload = {
        "containers": {
            "Inventories": {
                "items": [
                    {"id": "Weapon_Material_08", "name": "Polished Broadplate Metal", "count": 2},
                    {"id": "Ac_Material_1", "name": "Tainted Crystal Shard", "count": 15},
                    {"id": "Medi_Material_2", "name": "Skilled Healer's Memory", "count": 0},
                ]
            }
        }
    }

    full = plan_upgrade_materials(payload, data_lua, near=(110.0, 205.0, 0.0))
    assert full["map_database_available"] is True
    assert full["counts_populated"] is True
    by_id = {m["id"]: m for m in full["materials"]}

    bm = by_id["Weapon_Material_08"]
    assert bm["name"] == "Polished Broadplate Metal"
    assert bm["owned_count"] == 2
    assert bm["world_spots_count"] == 2
    assert bm["world_total_quantity"] == 5
    # HouJie (100, 200, 0) is closer to (110, 205, 0) than PangZhen (500, 600, 0)
    assert bm["top_spots"][0]["map"] == "HouJie"
    assert bm["top_spots"][0]["distance"] < bm["top_spots"][1]["distance"]

    low = plan_upgrade_materials(payload, data_lua, max_count=2)
    low_ids = {m["id"] for m in low["materials"]}
    assert "Weapon_Material_08" in low_ids
    assert "Medi_Material_2" in low_ids
    assert "Ac_Material_1" not in low_ids

    houjie = plan_upgrade_materials(payload, data_lua, map_name="houjie")
    assert [m["id"] for m in houjie["materials"]] == ["Weapon_Material_08"]


def test_planner_tools_registered() -> None:
    tool_names = {t.name for t in mcp._tool_manager.list_tools()}
    assert {"pbz_get_loadout", "pbz_material_tracker"}.issubset(tool_names)
