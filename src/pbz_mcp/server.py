"""FastMCP server for Phantom Blade Zero (PBZ) via UE4SS live state bridge."""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer

from .bridge import BridgeError, PBZBridgeClient
from .catalog import (
    diff_owned_weapons,
    enrich_weapons_list,
    search_collectibles,
    search_weapon_catalog,
)
from .config import load_config
from .game_info import (
    get_process_status,
    list_installed_mods,
    list_save_files,
    read_ue4ss_log,
)
from .manager import (
    backup_saves,
    close_game,
    diagnose_crashes,
    launch_game,
    list_backups,
    list_mod_configs,
    read_mod_config,
    restore_backup,
    set_mod_enabled,
    update_mod_config,
)
from .mod_installer import audit_mod_zip, install_mod_zip
from .planner import build_loadout_summary, plan_upgrade_materials

config = load_config()
bridge = PBZBridgeClient(config)

mcp = MCPServer(
    name="phantom-blade-zero",
    instructions=(
        "MCP server for inspecting and interacting with Phantom Blade Zero (PBZ) on this PC "
        "through its local single-player UE4SS live state bridge (PBZMcpBridge). "
        "Start with pbz_status() to check if PBZ.exe and the live bridge are active."
    ),
)


@mcp.resource("pbz://state/latest", mime_type="application/json")
def latest_state_resource() -> str:
    """Latest periodic telemetry snapshot written by the in-game UE4SS bridge."""
    snap = bridge.read_snapshot()
    if snap is None:
        return json.dumps({"available": False, "message": "No snapshot found (game may not be running)."})
    return json.dumps(snap, indent=2)


@mcp.resource("pbz://inventory/latest", mime_type="application/json")
def latest_inventory_resource() -> str:
    """Latest persisted inventory & weapon cache written automatically while playing in-world."""
    inv = bridge.read_inventory_cache()
    if inv is None:
        return json.dumps(
            {
                "available": False,
                "message": "No cached inventory found yet. Enter a save in Phantom Blade Zero once to populate it.",
            }
        )
    return json.dumps(inv, indent=2)


@mcp.tool()
def pbz_status() -> dict[str, Any]:
    """Check Phantom Blade Zero process status, UE4SS & bridge mod installation, and live heartbeat."""
    proc = get_process_status()
    snap = bridge.read_snapshot()
    inv_cache = bridge.read_inventory_cache()
    return {
        "game_dir": str(config.game_dir),
        "game_installed": config.exe_path.exists(),
        "ue4ss_installed": (config.ue4ss_dir / "UE4SS.dll").exists(),
        "bridge_mod_installed": (config.bridge_mod_dir / "Scripts" / "main.lua").exists(),
        "bridge_mod_enabled": (config.bridge_mod_dir / "enabled.txt").exists(),
        "ipc_dir": str(config.ipc_dir),
        "process": proc,
        "bridge_live": bool(snap and snap.get("_snapshot_fresh")),
        "inventory_cache_available": inv_cache is not None,
        "inventory_cache_info": (
            {
                "cached_at": inv_cache.get("_cached_at"),
                "age_sec": inv_cache.get("_cache_age_sec"),
                "level_name": inv_cache.get("level_name"),
                "containers": list((inv_cache.get("containers") or {}).keys()),
            }
            if inv_cache
            else None
        ),
        "latest_snapshot_summary": (
            {
                "bridge_version": snap.get("bridge_version"),
                "heartbeat": snap.get("heartbeat"),
                "age_sec": snap.get("_snapshot_age_sec"),
                "fresh": snap.get("_snapshot_fresh"),
                "in_world": snap.get("in_world"),
                "level_name": snap.get("level_name"),
                "health": snap.get("health"),
            }
            if snap
            else None
        ),
    }


@mcp.tool()
def pbz_ping() -> dict[str, Any]:
    """Ping the live in-game UE4SS bridge and return round-trip latency and hook status."""
    return bridge.call("ping")


@mcp.tool()
def pbz_get_state(include_attributes: bool = True, live: bool = True) -> dict[str, Any]:
    """Read live Phantom Blade Zero player & world state (position, HP, attributes, accessories, combat log).

    Args:
        include_attributes: If True, also enumerate all player Gameplay Ability System AttributeSets.
        live: If True, perform an immediate RPC query; if False, return the latest cached 500ms snapshot.
    """
    if not live:
        snap = bridge.read_snapshot()
        if snap is None:
            raise BridgeError("No cached telemetry snapshot available. Launch Phantom Blade Zero first.")
        return {"ok": True, "cached": True, "result": snap}
    return bridge.call("get_state", {"include_attributes": include_attributes})


@mcp.tool()
def pbz_get_attributes() -> dict[str, Any]:
    """Dump all Gameplay Ability System AttributeSets and values currently active on the player."""
    return bridge.call("get_attributes")


@mcp.tool()
def pbz_get_nearby_actors(
    class_name: str = "Character",
    max_distance: float = 5000.0,
    limit: int = 25,
    include_health: bool = True,
) -> dict[str, Any]:
    """Find actors near the player (e.g. enemies, bosses, NPCs) sorted by distance with optional live HP.

    Args:
        class_name: Unreal class name to search via FindAllOf (e.g. 'Character', 'Pawn', 'Actor').
        max_distance: Maximum distance from the player in Unreal units (cm).
        limit: Maximum number of nearest actors to return (up to 100).
        include_health: If True, also query each actor's BasicAttributeSet Health/Health_Max.
    """
    return bridge.call(
        "get_nearby_actors",
        {
            "class_name": class_name,
            "max_distance": max_distance,
            "limit": limit,
            "include_health": include_health,
        },
    )


@mcp.tool()
def pbz_find_objects(
    class_name: str,
    name_contains: str | None = None,
    limit: int = 30,
) -> dict[str, Any]:
    """Search loaded Unreal Engine objects by class name and optional name filter.

    Args:
        class_name: Unreal class name passed to FindAllOf (e.g. 'PBZGameSystem', 'Character', 'UserWidget').
        name_contains: Optional case-insensitive substring to match against each object's FullName.
        limit: Maximum objects to return (up to 100).
    """
    return bridge.call(
        "find_objects",
        {
            "class_name": class_name,
            "name_contains": name_contains,
            "limit": limit,
        },
    )


@mcp.tool()
def pbz_inspect_object(
    target: str = "player",
    properties: list[str] | None = None,
    list_properties: bool = False,
    max_properties: int = 120,
) -> dict[str, Any]:
    """Inspect a live Unreal object in Phantom Blade Zero.

    Args:
        target: Shortcut ('player', 'controller', 'world', 'asc', 'backpack') or full UE object path/class name.
        properties: Optional list of property names to read from the object.
        list_properties: If True, walk the class hierarchy and list discovered UProperty names.
        max_properties: Maximum number of UProperties to return when list_properties=True (up to 300).
    """
    return bridge.call(
        "inspect_object",
        {
            "target": target,
            "properties": properties or [],
            "list_properties": list_properties,
            "max_properties": max_properties,
        },
    )


@mcp.tool()
def pbz_get_item_info(item_id: str) -> dict[str, Any]:
    """Resolve localized item name and description from PBZBackPackSubsystem by item ID."""
    return bridge.call("get_item_info", {"item_id": item_id})


@mcp.tool()
def pbz_weapon_catalog(
    slot_type: str | None = None,
    archetype: str | None = None,
    query: str | None = None,
) -> dict[str, Any]:
    """Search the offline Phantom Blade Zero catalog of Primary Weapons and Phantom Edges (works without running the game).

    Args:
        slot_type: Optional filter: 'primary' or 'phantom_edge'.
        archetype: Optional filter (e.g. 'One-Handed', 'Dual-Wield', 'Two-Handed', 'Destructive', 'Ranged', 'Martial', 'Summoning', 'Artifice').
        query: Optional case-insensitive search term matched against weapon name, source, or notes.
    """
    return search_weapon_catalog(slot_type=slot_type, archetype=archetype, query=query)


def _filter_inventory_result(
    result: dict[str, Any],
    filter_text: str | None,
    max_per_container: int,
) -> dict[str, Any]:
    """Apply optional substring filter and item cap to a cached inventory payload."""
    needle = filter_text.strip().lower() if filter_text else None
    cap = max(1, min(max_per_container, 500))
    filtered_containers: dict[str, Any] = {}
    containers = result.get("containers") or {}
    if isinstance(containers, dict):
        for cname, cdata in containers.items():
            if not isinstance(cdata, dict):
                continue
            items = cdata.get("items") or []
            matched = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                if needle:
                    iid = str(item.get("id") or "").lower()
                    iname = str(item.get("name") or "").lower()
                    if needle not in iid and needle not in iname:
                        continue
                matched.append(item)
                if len(matched) >= cap:
                    break
            filtered_containers[cname] = {
                "total": cdata.get("total", len(items)),
                "returned": len(matched),
                "items": matched,
            }
    out = dict(result)
    out["containers"] = filtered_containers
    return out


def _collect_item_names_and_st(result: dict[str, Any]) -> tuple[list[str], set[str]]:
    names: list[str] = []
    soul_tempered_ids: set[str] = set()
    containers = result.get("containers") or {}
    if isinstance(containers, dict):
        for cdata in containers.values():
            if isinstance(cdata, dict):
                for item in cdata.get("items") or []:
                    if isinstance(item, dict):
                        iid = item.get("id")
                        if item.get("name"):
                            names.append(str(item["name"]))
                        if iid:
                            names.append(str(iid))
                            if item.get("soul_tempered") is True:
                                soul_tempered_ids.add(str(iid))
    return names, soul_tempered_ids


@mcp.tool()
def pbz_get_inventory(
    filter_text: str | None = None,
    compare_weapon_catalog: bool = True,
    max_per_container: int = 300,
    prefer_live: bool = True,
) -> dict[str, Any]:
    """Read owned weapons, accessories, and inventory items (live when playing, or automatically from offline cache).

    Args:
        filter_text: Optional case-insensitive substring filter on item ID or localized display name.
        compare_weapon_catalog: If True, cross-reference owned item names against the PBZ weapon catalog to show missing weapons.
        max_per_container: Maximum items returned per backpack TMap container (up to 500).
        prefer_live: If True, query the live UE4SS bridge when running and fall back to inventory_cache.json when offline.
    """
    resp: dict[str, Any] | None = None
    snap = bridge.read_snapshot() if prefer_live else None
    bridge_is_live = bool(snap and snap.get("_snapshot_fresh"))

    if prefer_live and bridge_is_live:
        try:
            resp = bridge.call(
                "get_inventory",
                {
                    "filter_text": filter_text or "",
                    "max_per_container": max_per_container,
                },
            )
            resp["source"] = "live"
            resp["cached"] = False
            if not filter_text and isinstance(resp.get("result"), dict) and resp["result"].get("in_world"):
                bridge.write_inventory_cache(resp["result"])
        except BridgeError:
            resp = None

    if resp is None:
        cached = bridge.read_inventory_cache()
        if cached is not None:
            filtered = _filter_inventory_result(cached, filter_text, max_per_container)
            resp = {
                "ok": True,
                "source": "cache",
                "cached": True,
                "cached_at": cached.get("_cached_at"),
                "cache_age_sec": cached.get("_cache_age_sec"),
                "result": filtered,
            }
        elif prefer_live:
            # No cache yet and live snapshot wasn't fresh: attempt direct RPC in case state.json hasn't ticked yet
            try:
                resp = bridge.call(
                    "get_inventory",
                    {
                        "filter_text": filter_text or "",
                        "max_per_container": max_per_container,
                    },
                )
                resp["source"] = "live"
                resp["cached"] = False
                if not filter_text and isinstance(resp.get("result"), dict) and resp["result"].get("in_world"):
                    bridge.write_inventory_cache(resp["result"])
            except BridgeError as exc:
                raise BridgeError(
                    "Game is not running and no offline inventory cache exists yet. "
                    "Launch Phantom Blade Zero and load your save once (~3s) so PBZMcpBridge saves inventory_cache.json."
                ) from exc
        else:
            raise BridgeError(
                "No offline inventory cache found yet. Launch Phantom Blade Zero and load your save once (~3s) to populate it."
            )

    if compare_weapon_catalog and isinstance(resp.get("result"), dict):
        # Always compute weapon catalog diff against full unfiltered cache if filter_text was set on cached reads
        diff_source = resp["result"]
        if resp.get("cached") and filter_text:
            full_cache = bridge.read_inventory_cache()
            if full_cache is not None:
                diff_source = full_cache
        names, st_ids = _collect_item_names_and_st(diff_source)
        resp["weapon_catalog_diff"] = diff_owned_weapons(names, soul_tempered_ids=st_ids)
    return resp


@mcp.tool()
def pbz_get_weapons(
    slot_type: str | None = None,
    min_level: int | None = None,
    only_soul_tempered: bool = False,
    include_missing: bool = True,
    prefer_live: bool = True,
) -> dict[str, Any]:
    """List owned Primary Weapons and Phantom Edges with upgrade levels, Soul-Tempered status, and missing catalog weapons.

    Works live when Phantom Blade Zero is running, and automatically falls back to offline inventory_cache.json when closed.

    Args:
        slot_type: Optional filter: 'primary' or 'phantom_edge'.
        min_level: Optional minimum upgrade level filter (e.g. 5).
        only_soul_tempered: If True, only return weapons with Soul Tempering (bAlreadySnapSoul) enabled.
        include_missing: If True, also include catalog weapons not yet owned.
        prefer_live: If True, query live UE4SS bridge first and fall back to offline cache when game is closed.
    """
    inv_resp = pbz_get_inventory(
        filter_text=None,
        compare_weapon_catalog=include_missing,
        max_per_container=500,
        prefer_live=prefer_live,
    )
    result = inv_resp.get("result") or {}
    containers = result.get("containers") or {}
    raw_primary = (containers.get("MainWeaponInfos") or {}).get("items") or []
    raw_edges = (containers.get("ShaqiWeaponInfos") or {}).get("items") or []

    primary = enrich_weapons_list(raw_primary, "primary")
    edges = enrich_weapons_list(raw_edges, "phantom_edge")

    def _keep(w: dict[str, Any]) -> bool:
        if min_level is not None:
            lvl = w.get("level")
            if lvl is None or lvl < min_level:
                return False
        if only_soul_tempered and w.get("soul_tempered") is not True:
            return False
        return True

    st_filter = slot_type.strip().lower() if slot_type else None
    primary_out = [w for w in primary if _keep(w)] if st_filter in (None, "primary") else []
    edges_out = [w for w in edges if _keep(w)] if st_filter in (None, "phantom_edge") else []

    out: dict[str, Any] = {
        "ok": True,
        "source": inv_resp.get("source"),
        "cached": inv_resp.get("cached", False),
        "cached_at": inv_resp.get("cached_at"),
        "level_name": result.get("level_name"),
        "primary_count": len(primary_out),
        "phantom_edge_count": len(edges_out),
        "levels_populated": any(w.get("level") is not None for w in primary + edges),
        "primary_weapons": primary_out,
        "phantom_edges": edges_out,
    }
    if include_missing and isinstance(inv_resp.get("weapon_catalog_diff"), dict):
        missing = inv_resp["weapon_catalog_diff"].get("missing") or []
        out["missing_primary"] = [w for w in missing if w["slot_type"] == "primary"]
        out["missing_phantom_edges"] = [w for w in missing if w["slot_type"] == "phantom_edge"]
    return out


@mcp.tool()
def pbz_get_loadout(prefer_live: bool = True) -> dict[str, Any]:
    """Read equipped Primary Weapons, Phantom Edges, Accessories, and Gourd/Medicine levels (live or offline cache)."""
    inv_resp = pbz_get_inventory(
        filter_text=None,
        compare_weapon_catalog=False,
        max_per_container=500,
        prefer_live=prefer_live,
    )
    summary = build_loadout_summary(inv_resp.get("result") or {})
    return {
        "ok": True,
        "source": inv_resp.get("source"),
        "cached": inv_resp.get("cached", False),
        "cached_at": inv_resp.get("cached_at"),
        **summary,
    }


@mcp.tool()
def pbz_material_tracker(
    category: str | None = None,
    query: str | None = None,
    max_count: int | None = None,
    map_name: str | None = None,
    use_live_position: bool = False,
    spots_per_material: int = 5,
    prefer_live: bool = True,
) -> dict[str, Any]:
    """Track upgrade material stock (Weapon_Material_*, Ac_Material_*, Medi_Material_*, Reforge) linked to PBZMapMarkers farming locations.

    Works fully offline using inventory_cache.json + PBZMapMarkers/Scripts/data.lua, or live with distance sorting.

    Args:
        category: Optional category: 'weapon_metal', 'weapon_special', 'accessory', 'medicine', 'reforge', 'utility'.
        query: Optional substring filter matched against material ID or localized name (e.g. 'Broadplate', 'Healer', 'Weapon_Material_08').
        max_count: Optional upper bound on owned quantity to spotlight low-stock materials.
        map_name: Optional map filter (e.g. 'HouJie', 'PangZhen', 'XiGu', 'XiMeng').
        use_live_position: If True, sort farming spots by 3D distance from your live in-game player coordinates.
        spots_per_material: Maximum farming spots returned per material (up to 25).
        prefer_live: If True, read live inventory when game is running and fall back to offline cache when closed.
    """
    inv_resp = pbz_get_inventory(
        filter_text=None,
        compare_weapon_catalog=False,
        max_per_container=500,
        prefer_live=prefer_live,
    )
    near: tuple[float, float, float] | None = None
    if use_live_position:
        snap = bridge.read_snapshot()
        loc = None
        if snap and snap.get("_snapshot_fresh") and isinstance(snap.get("player"), dict):
            loc = snap["player"].get("location")
        if loc is None:
            live_resp = bridge.call("get_state", {"include_attributes": False})
            loc = ((live_resp.get("result") or {}).get("player") or {}).get("location")
        if not isinstance(loc, dict) or not all(k in loc for k in ("x", "y", "z")):
            raise BridgeError("Could not read live player location (make sure you are loaded in-world).")
        near = (float(loc["x"]), float(loc["y"]), float(loc["z"]))

    data_lua = config.mods_dir / "PBZMapMarkers" / "Scripts" / "data.lua"
    report = plan_upgrade_materials(
        inventory_payload=inv_resp.get("result") or {},
        data_lua_path=data_lua,
        category=category,
        query=query,
        max_count=max_count,
        map_name=map_name,
        near=near,
        spots_per_material=spots_per_material,
    )
    return {
        "ok": True,
        "source": inv_resp.get("source"),
        "cached": inv_resp.get("cached", False),
        "cached_at": inv_resp.get("cached_at"),
        **report,
    }


@mcp.tool()
def pbz_check_items_owned(item_ids: list[str], prefer_live: bool = True) -> dict[str, Any]:
    """Check whether specific internal item IDs are owned (live via UE4SS, or from offline inventory cache when game is closed)."""
    snap = bridge.read_snapshot() if prefer_live else None
    if prefer_live and snap and snap.get("_snapshot_fresh"):
        try:
            resp = bridge.call("check_items_owned", {"item_ids": item_ids})
            resp["source"] = "live"
            return resp
        except BridgeError:
            pass

    cached = bridge.read_inventory_cache()
    if cached is not None:
        id_to_container: dict[str, str] = {}
        containers = cached.get("containers") or {}
        if isinstance(containers, dict):
            for cname, cdata in containers.items():
                if isinstance(cdata, dict):
                    for item in cdata.get("items") or []:
                        if isinstance(item, dict) and item.get("id"):
                            id_to_container.setdefault(str(item["id"]).lower(), cname)
        owned = []
        missing = []
        for raw_id in item_ids:
            sid = str(raw_id)
            container = id_to_container.get(sid.lower())
            if container:
                owned.append({"id": sid, "container": container})
            else:
                missing.append(sid)
        return {
            "ok": True,
            "source": "cache",
            "cached": True,
            "cached_at": cached.get("_cached_at"),
            "cache_age_sec": cached.get("_cache_age_sec"),
            "result": {
                "in_world": False,
                "checked": len(item_ids),
                "owned_count": len(owned),
                "missing_count": len(missing),
                "owned": owned,
                "missing": missing,
            },
        }

    return bridge.call("check_items_owned", {"item_ids": item_ids})


@mcp.tool()
def pbz_find_collectibles(
    map_name: str | None = None,
    category: str | None = None,
    query: str | None = None,
    near_x: float | None = None,
    near_y: float | None = None,
    near_z: float | None = None,
    use_live_position: bool = False,
    limit: int = 25,
) -> dict[str, Any]:
    """Search Phantom Blade Zero map collectibles from PBZMapMarkers data (offline or sorted by live player distance).

    Args:
        map_name: Optional map filter (e.g. 'XiGu', 'PangZhen', 'FuJiZhiLin', 'LuJiaCun', 'MeiGuHu', 'HouJie', 'XiMeng').
        category: Optional category ('materials', 'letters', 'questitems', 'dust', 'carvings', 'talismans', 'treasures').
        query: Optional substring filter matched against item IDs, actor IDs, or container type ('chest'/'ground').
        near_x: Optional X coordinate for 3D distance sorting.
        near_y: Optional Y coordinate for 3D distance sorting.
        near_z: Optional Z coordinate for 3D distance sorting.
        use_live_position: If True, read the player's current (x, y, z) from the live UE4SS bridge and sort nearest first.
        limit: Maximum entries to return (up to 100).
    """
    near: tuple[float, float, float] | None = None
    if use_live_position:
        snap = bridge.read_snapshot()
        loc = None
        if snap and snap.get("_snapshot_fresh") and isinstance(snap.get("player"), dict):
            loc = snap["player"].get("location")
        if loc is None:
            live_resp = bridge.call("get_state", {"include_attributes": False})
            player = (live_resp.get("result") or {}).get("player") or {}
            loc = player.get("location")
        if not isinstance(loc, dict) or not all(k in loc for k in ("x", "y", "z")):
            raise BridgeError("Could not read live player location (make sure you are loaded in-world).")
        near = (float(loc["x"]), float(loc["y"]), float(loc["z"]))
    elif near_x is not None and near_y is not None and near_z is not None:
        near = (near_x, near_y, near_z)

    data_lua = config.mods_dir / "PBZMapMarkers" / "Scripts" / "data.lua"
    return search_collectibles(
        data_lua_path=data_lua,
        map_name=map_name,
        category=category,
        query=query,
        near=near,
        limit=limit,
    )


@mcp.tool()
def pbz_get_combat_log(limit: int = 30) -> dict[str, Any]:
    """Return recent live player attack and Sha-Chi / Combat Art ability activations."""
    return bridge.call("get_combat_log", {"limit": limit})


@mcp.tool()
def pbz_exec_console_command(command: str) -> dict[str, Any]:
    """Execute a UE5 console command inside single-player Phantom Blade Zero (e.g. 'stat fps', 'showdebug abilitysystem')."""
    return bridge.call("exec_console_command", {"command": command})


@mcp.tool()
def pbz_set_time_dilation(scale: float) -> dict[str, Any]:
    """Set global time dilation in single-player Phantom Blade Zero (clamped to 0.05..5.0; 1.0 = normal speed)."""
    return bridge.call("set_time_dilation", {"scale": scale})


@mcp.tool()
def pbz_teleport_player(x: float, y: float, z: float) -> dict[str, Any]:
    """Teleport the player pawn to world coordinates (x, y, z) in single-player Phantom Blade Zero."""
    return bridge.call("teleport_player", {"x": x, "y": y, "z": z})


@mcp.tool()
def pbz_read_ue4ss_log(lines: int = 80, contains: str | None = None) -> dict[str, Any]:
    """Read the tail of UE4SS.log with an optional case-insensitive filter (works even when the game is closed)."""
    return read_ue4ss_log(config, lines=lines, contains=contains)


@mcp.tool()
def pbz_list_mods() -> dict[str, Any]:
    """List all UE4SS mods installed in Phantom Blade Zero and whether they are enabled."""
    return list_installed_mods(config)


@mcp.tool()
def pbz_list_saves() -> dict[str, Any]:
    """List Phantom Blade Zero save and settings files with sizes and timestamps."""
    return list_save_files(config)


@mcp.tool()
def pbz_backup_saves(label: str = "manual") -> dict[str, Any]:
    """Create a timestamped backup of Phantom Blade Zero save games and settings files.

    Args:
        label: Descriptive label for this backup (e.g. 'before-you-loong', 'pre-mod-test').
    """
    return backup_saves(config, label=label)


@mcp.tool()
def pbz_list_backups() -> dict[str, Any]:
    """List all Phantom Blade Zero save backups created by pbz_backup_saves."""
    return list_backups(config)


@mcp.tool()
def pbz_restore_backup(backup_name: str, create_safety_backup: bool = True) -> dict[str, Any]:
    """Restore a save backup (blocked if PBZ.exe is running; automatically creates a pre-restore safety backup by default)."""
    return restore_backup(config, backup_name=backup_name, create_safety_backup=create_safety_backup)


@mcp.tool()
def pbz_set_mod_enabled(mod_name: str, enabled: bool) -> dict[str, Any]:
    """Enable or disable an installed UE4SS mod (updates mods.txt or enabled.txt; restart game if currently running)."""
    return set_mod_enabled(config, mod_name=mod_name, enabled=enabled)


@mcp.tool()
def pbz_list_mod_configs(mod_name: str | None = None) -> dict[str, Any]:
    """List readable UE4SS, mod, and ReShade configuration files inside the Phantom Blade Zero installation."""
    return list_mod_configs(config, mod_name=mod_name)


@mcp.tool()
def pbz_read_mod_config(relative_path: str) -> dict[str, Any]:
    """Read a mod or UE4SS config file (relative path inside the PBZ game directory, as returned by pbz_list_mod_configs)."""
    return read_mod_config(config, relative_path=relative_path)


@mcp.tool()
def pbz_update_mod_config(relative_path: str, content: str, create_backup: bool = True) -> dict[str, Any]:
    """Update a mod or UE4SS config file inside the PBZ directory (automatically creates a .bak copy by default)."""
    return update_mod_config(config, relative_path=relative_path, content=content, create_backup=create_backup)


@mcp.tool()
def pbz_launch_game(wait_for_bridge_sec: float = 0.0) -> dict[str, Any]:
    """Launch Phantom Blade Zero (PBZ.exe) if not already running, optionally waiting up to 60s for the UE4SS bridge."""
    return launch_game(config, bridge=bridge, wait_for_bridge_sec=wait_for_bridge_sec)


@mcp.tool()
def pbz_close_game(force: bool = False) -> dict[str, Any]:
    """Close Phantom Blade Zero (PBZ.exe) cleanly, or forcefully when force=True."""
    return close_game(force=force)


@mcp.tool()
def pbz_diagnose_crashes(max_findings: int = 60) -> dict[str, Any]:
    """Inspect UE4SS crash dumps (.dmp) and scan UE4SS.log for mod errors, exceptions, and slow ticks."""
    return diagnose_crashes(config, max_findings=max_findings)


@mcp.tool()
def pbz_audit_mod_zip(zip_path: str) -> dict[str, Any]:
    """Audit a Nexus/mod ZIP archive before installing (detects .pak JS overrides, loader DLL overwrites, and layout)."""
    return audit_mod_zip(config, zip_path=zip_path)


@mcp.tool()
def pbz_install_mod_zip(
    zip_path: str,
    allow_unsafe_pak_js: bool = False,
    overwrite_loader_files: bool = False,
    auto_enable_ue4ss: bool = True,
) -> dict[str, Any]:
    """Safely audit and install a Phantom Blade Zero mod ZIP into the correct target folders.

    Blocks .pak archives that override stock .js scripts (which cause {ButtonText} without CPP Bypass) unless
    allow_unsafe_pak_js=True, skips bundled UE4SS/loader DLLs by default to protect your working setup,
    and automatically creates enabled.txt for UE4SS Lua mods.
    """
    return install_mod_zip(
        config,
        zip_path=zip_path,
        allow_unsafe_pak_js=allow_unsafe_pak_js,
        overwrite_loader_files=overwrite_loader_files,
        auto_enable_ue4ss=auto_enable_ue4ss,
    )


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
