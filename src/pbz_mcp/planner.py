"""Equipped loadout summary and upgrade material planner linked to PBZMapMarkers data."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from .catalog import enrich_weapons_list, load_map_collectibles, resolve_weapon_entry

MATERIAL_PREFIX_CATEGORIES = (
    ("Weapon_Material_", "weapon"),
    ("Ac_Material_", "accessory"),
    ("Medi_Material_", "medicine"),
    ("Return_Weapon_", "reforge"),
    ("Return_ShaqiWeapon_", "reforge"),
    ("Item_Traversing", "utility"),
)


def classify_material_id(item_id: str) -> str | None:
    """Return the material category for an internal PBZ item ID, or None if not an upgrade material."""
    if item_id.startswith("Weapon_Material_"):
        suffix = item_id[len("Weapon_Material_") :]
        if suffix.isdigit() and 1 <= int(suffix) <= 9:
            return "weapon_metal"
        return "weapon_special"
    for prefix, cat in MATERIAL_PREFIX_CATEGORIES:
        if item_id.startswith(prefix):
            return cat
    return None


def _parse_item_spec(spec: str) -> list[tuple[str, int]]:
    """Parse PBZMapMarkers item spec strings like 'Weapon_Material_08:2|Ac_Material_1:1'."""
    parsed: list[tuple[str, int]] = []
    for part in spec.split("|"):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            iid, qty_str = part.split(":", 1)
            qty = int(qty_str) if qty_str.strip().isdigit() else 1
        else:
            iid, qty = part, 1
        iid = iid.strip()
        if iid:
            parsed.append((iid, qty))
    return parsed


def build_loadout_summary(inventory_payload: dict[str, Any]) -> dict[str, Any]:
    """Build a structured loadout summary (equipped weapons, accessories, gourd/medicines) from live or cached inventory."""
    containers = inventory_payload.get("containers") or {}
    loadout_raw = inventory_payload.get("loadout") or {}

    raw_primary = (containers.get("MainWeaponInfos") or {}).get("items") or []
    raw_edges = (containers.get("ShaqiWeaponInfos") or {}).get("items") or []
    raw_meds = (containers.get("MedicineInfos") or {}).get("items") or []
    raw_acc_map = (containers.get("Accessories") or {}).get("items") or []

    primary_by_id = {
        str(w["id"]).lower(): w for w in enrich_weapons_list(raw_primary, "primary") if w.get("id")
    }
    edges_by_id = {
        str(w["id"]).lower(): w for w in enrich_weapons_list(raw_edges, "phantom_edge") if w.get("id")
    }
    acc_level_by_id = {
        str(a["id"]).lower(): a.get("level") for a in raw_acc_map if isinstance(a, dict) and a.get("id")
    }

    def _enrich_equipped_list(raw_slots: list[Any], lookup: dict[str, dict[str, Any]], slot_type: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for idx, entry in enumerate(raw_slots):
            if isinstance(entry, dict):
                wid = str(entry.get("id") or "")
                slot_idx = entry.get("slot", idx)
            else:
                wid = str(entry)
                slot_idx = idx
            if not wid or wid == "None":
                continue
            matched = lookup.get(wid.lower())
            if matched:
                item = dict(matched)
                item["slot"] = slot_idx
                out.append(item)
            else:
                cat = resolve_weapon_entry(wid)
                out.append(
                    {
                        "slot": slot_idx,
                        "id": wid,
                        "name": cat.name if cat else wid,
                        "slot_type": cat.slot_type if cat else slot_type,
                        "archetype": cat.archetype if cat else "Unknown",
                        "level": entry.get("level") if isinstance(entry, dict) else None,
                        "soul_tempered": entry.get("soul_tempered") if isinstance(entry, dict) else None,
                    }
                )
        return out

    equipped_primary = _enrich_equipped_list(
        loadout_raw.get("equipped_primary") or [], primary_by_id, "primary"
    )
    equipped_edges = _enrich_equipped_list(
        loadout_raw.get("equipped_phantom_edges") or [], edges_by_id, "phantom_edge"
    )

    raw_eq_acc = loadout_raw.get("equipped_accessories") or inventory_payload.get("equipped_accessories") or []
    equipped_accessories: list[dict[str, Any]] = []
    for a in raw_eq_acc:
        if not isinstance(a, dict):
            continue
        aid = str(a.get("id") or "")
        equipped_accessories.append(
            {
                "slot": a.get("slot"),
                "id": aid,
                "name": a.get("name") or aid,
                "level": a.get("level") if a.get("level") is not None else acc_level_by_id.get(aid.lower()),
            }
        )

    medicines: list[dict[str, Any]] = []
    gourd: dict[str, Any] | None = None
    for m in raw_meds:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id") or "")
        entry = {
            "id": mid,
            "name": m.get("name") or mid,
            "level": m.get("level"),
            "count": m.get("count"),
        }
        if mid.lower() == "hulu":
            gourd = entry
        medicines.append(entry)

    return {
        "level_name": inventory_payload.get("level_name"),
        "ng_cycle": inventory_payload.get("ng_cycle"),
        "equipped_primary_count": len(equipped_primary),
        "equipped_phantom_edges_count": len(equipped_edges),
        "equipped_accessories_count": len(equipped_accessories),
        "equipped_primary": equipped_primary,
        "equipped_phantom_edges": equipped_edges,
        "equipped_accessories": equipped_accessories,
        "gourd": gourd,
        "medicines_count": len(medicines),
        "medicines": medicines,
        "total_owned_primary": len(primary_by_id),
        "total_owned_phantom_edges": len(edges_by_id),
    }


def plan_upgrade_materials(
    inventory_payload: dict[str, Any],
    data_lua_path: Path,
    category: str | None = None,
    query: str | None = None,
    max_count: int | None = None,
    map_name: str | None = None,
    near: tuple[float, float, float] | None = None,
    spots_per_material: int = 5,
) -> dict[str, Any]:
    """Cross-reference owned upgrade materials with PBZMapMarkers collectible farming spots."""
    containers = inventory_payload.get("containers") or {}
    inv_items = (containers.get("Inventories") or {}).get("items") or []

    # 1. Index owned materials from Inventories
    owned_by_id: dict[str, dict[str, Any]] = {}
    for it in inv_items:
        if not isinstance(it, dict):
            continue
        iid = str(it.get("id") or "")
        cat = classify_material_id(iid)
        if cat is None:
            continue
        owned_by_id[iid] = {
            "id": iid,
            "name": str(it.get("name") or iid),
            "category": cat,
            "owned_count": it.get("count"),
        }

    # 2. Index all PBZMapMarkers collectible spots by material ID
    map_f = map_name.strip().lower() if map_name else None
    spots_by_id: dict[str, list[dict[str, Any]]] = {}
    map_db_available = data_lua_path.exists()
    if map_db_available:
        for entry in load_map_collectibles(data_lua_path):
            if map_f and map_f not in entry["map"].lower():
                continue
            for iid, qty in _parse_item_spec(entry["items"]):
                cat = classify_material_id(iid)
                if cat is None:
                    continue
                spot: dict[str, Any] = {
                    "map": entry["map"],
                    "location": entry["location"],
                    "quantity": qty,
                    "container": entry["container"],
                    "category": entry["category"],
                }
                if near is not None:
                    dx = entry["location"]["x"] - near[0]
                    dy = entry["location"]["y"] - near[1]
                    dz = entry["location"]["z"] - near[2]
                    spot["distance"] = round(math.sqrt(dx * dx + dy * dy + dz * dz), 2)
                spots_by_id.setdefault(iid, []).append(spot)

    # 3. Union of owned materials and map-known materials
    all_ids = sorted(set(owned_by_id.keys()) | set(spots_by_id.keys()))
    cat_f = category.strip().lower() if category else None
    q_f = query.strip().lower() if query else None
    cap_spots = max(1, min(spots_per_material, 25))

    results: list[dict[str, Any]] = []
    counts_populated = False

    for iid in all_ids:
        owned_info = owned_by_id.get(iid)
        mat_cat = owned_info["category"] if owned_info else classify_material_id(iid)
        if mat_cat is None:
            continue
        mat_name = owned_info["name"] if owned_info else iid
        owned_cnt = owned_info["owned_count"] if owned_info else 0
        if owned_info and owned_info["owned_count"] is not None:
            counts_populated = True

        if cat_f and mat_cat.lower() != cat_f:
            continue
        if q_f and q_f not in f"{iid} {mat_name} {mat_cat}".lower():
            continue
        if max_count is not None:
            if owned_cnt is None or owned_cnt > max_count:
                continue

        spots = spots_by_id.get(iid, [])
        if map_f and not spots:
            continue
        if near is not None:
            spots = sorted(spots, key=lambda s: s["distance"])
        else:
            spots = sorted(spots, key=lambda s: (-s["quantity"], s["map"]))

        maps_breakdown: dict[str, int] = {}
        total_qty = 0
        for s in spots:
            maps_breakdown[s["map"]] = maps_breakdown.get(s["map"], 0) + s["quantity"]
            total_qty += s["quantity"]

        results.append(
            {
                "id": iid,
                "name": mat_name,
                "category": mat_cat,
                "owned_count": owned_cnt,
                "world_spots_count": len(spots),
                "world_total_quantity": total_qty,
                "maps_quantity": dict(sorted(maps_breakdown.items(), key=lambda kv: (-kv[1], kv[0]))),
                "top_spots": spots[:cap_spots],
            }
        )

    # Sort: lowest owned_count first (when known), then by most world spots
    results.sort(
        key=lambda r: (
            r["owned_count"] is None,
            r["owned_count"] if r["owned_count"] is not None else 999999,
            r["category"],
            r["id"],
        )
    )

    return {
        "map_database_available": map_db_available,
        "counts_populated": counts_populated,
        "matched_materials": len(results),
        "near": {"x": near[0], "y": near[1], "z": near[2]} if near is not None else None,
        "materials": results,
    }
