"""Offline weapon catalog and PBZMapMarkers collectible tracker for Phantom Blade Zero."""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class WeaponEntry:
    name: str
    slot_type: str  # "primary" | "phantom_edge"
    archetype: str  # One-Handed, Dual-Wield, Two-Handed, Destructive, Ranged, Martial, Summoning, Artifice
    source: str
    notes: str = ""


WEAPON_CATALOG: tuple[WeaponEntry, ...] = (
    # --- Primary Weapons: One-Handed ---
    WeaponEntry("Wooden Sanguine", "primary", "One-Handed", "Story / Tutorial reward"),
    WeaponEntry("Sanguine", "primary", "One-Handed", "Default starting blade"),
    WeaponEntry("Jagged Steel", "primary", "One-Handed", "Dropped by Jagged Steel, the Frenzied Brute"),
    WeaponEntry("Tianxuan Bronze Sword", "primary", "One-Handed", "World exploration / progression"),
    WeaponEntry("The Fanatic's Broken Blade", "primary", "One-Handed", "Looted from Hua Qianxiao, the Sword Fanatic"),
    WeaponEntry(
        "The Fanatic's Drunken Sword",
        "primary",
        "One-Handed",
        "Soul-Tempered via Myst in Pangzhen",
        notes="Soul-Tempered variant",
    ),
    WeaponEntry("Wild Oriole Sword", "primary", "One-Handed", "World exploration / progression"),
    WeaponEntry("Tianmiao Wild Oriole Sword", "primary", "One-Handed", "World exploration / progression"),
    WeaponEntry("Soft Snake Sword", "primary", "One-Handed", "World exploration / progression"),
    WeaponEntry("Freezing Chaos", "primary", "One-Handed", "World exploration / progression"),
    WeaponEntry(
        "Infernal Rouge",
        "primary",
        "One-Handed",
        "Soul-Tempered via Myst in Pangzhen",
        notes="Soul-Tempered variant",
    ),
    WeaponEntry("Aureate", "primary", "One-Handed", "World exploration / progression"),
    # --- Primary Weapons: Dual-Wield ---
    WeaponEntry("Sanguine Twin", "primary", "Dual-Wield", "Found in Weeping Creek Valley"),
    WeaponEntry(
        "Shadowless Edge",
        "primary",
        "Dual-Wield",
        "Soul-Tempered via Myst in Pangzhen",
        notes="Soul-Tempered variant",
    ),
    WeaponEntry(
        "White Serpent & Crimson Viper",
        "primary",
        "Dual-Wield",
        "Looted from Bai Chilian, Lady of the Twin Serpents",
    ),
    WeaponEntry(
        "Fiend Saws",
        "primary",
        "Dual-Wield",
        "Looted from Mu Xiaokui, Young Mistress of the Order",
        notes="Missable via secret phase",
    ),
    WeaponEntry("Parting Hooks", "primary", "Dual-Wield", "World exploration / progression"),
    WeaponEntry("Baishan Stormswords", "primary", "Dual-Wield", "World exploration / progression"),
    WeaponEntry("Sundering Dual Axes", "primary", "Dual-Wield", "World exploration / progression"),
    WeaponEntry("Seamless Death", "primary", "Dual-Wield", "World exploration / progression"),
    WeaponEntry("The Lady's Fan", "primary", "Dual-Wield", "World exploration / progression"),
    # --- Primary Weapons: Two-Handed ---
    WeaponEntry("Sanguine Reach", "primary", "Two-Handed", "Early story / exploration"),
    WeaponEntry("Scarlet Wraithblade", "primary", "Two-Handed", "Dropped by Hua, Deadly Betrothed"),
    WeaponEntry("Outlaw Warblade", "primary", "Two-Handed", "Looted from Jing Ye, The Outlaw"),
    WeaponEntry("Armybreaker", "primary", "Two-Handed", "World exploration / progression"),
    WeaponEntry(
        "Blazing Edge",
        "primary",
        "Two-Handed",
        "Soul-Tempered via Myst in Pangzhen",
        notes="Soul-Tempered variant",
    ),
    WeaponEntry("Juggernaut", "primary", "Two-Handed", "World exploration / progression"),
    WeaponEntry("Crescent Blade", "primary", "Two-Handed", "World exploration / progression"),
    WeaponEntry("Bonesaw", "primary", "Two-Handed", "World exploration / progression"),
    WeaponEntry("Whiteshadow", "primary", "Two-Handed", "World exploration / progression"),
    # --- Phantom Edges: Destructive ---
    WeaponEntry(
        "Dread Axe",
        "phantom_edge",
        "Destructive",
        "Dropped by Peng Meng, The Axemaster (Weeping Creek Valley)",
        notes="Exploration tool: breaks iron chains",
    ),
    WeaponEntry(
        "Iron Gauntlets",
        "phantom_edge",
        "Destructive",
        "Looted from Stone Hand Iron Fever (Crimson Forest)",
    ),
    WeaponEntry(
        "Fire Meteor",
        "phantom_edge",
        "Destructive",
        "Looted from Blaze, Shadow Warden Captain (Pangzhen)",
    ),
    WeaponEntry(
        "Wolfjaw",
        "phantom_edge",
        "Destructive",
        "Looted from Wu Xuan, the Fallen General (Pangzhen)",
    ),
    WeaponEntry(
        "Bashpole",
        "phantom_edge",
        "Destructive",
        "Looted from Wan Jun, the Coppermaul (Mandate Encampment)",
    ),
    WeaponEntry("War Wagon", "phantom_edge", "Destructive", "Given by Old Man Gen (Meigu Lake)"),
    WeaponEntry(
        "Tiger Cannon",
        "phantom_edge",
        "Destructive",
        "Dropped by Lei Dang (Mirage Estate)",
        notes="Exploration tool: breaks weakened stone walls",
    ),
    # --- Phantom Edges: Ranged ---
    WeaponEntry(
        "Feather Bow",
        "phantom_edge",
        "Ranged",
        "Reward for 'Purge the Sect' quest (Weeping Creek Valley)",
        notes="Exploration tool: shoots bow targets and hanging objects",
    ),
    WeaponEntry("Flying Dagger", "phantom_edge", "Ranged", "Reward from Quick Hand Zhang (Crimson Forest)"),
    WeaponEntry(
        "You Loong's Deluge",
        "phantom_edge",
        "Ranged",
        "Looted from You Loong, Leader of the Blackwater Crew (Pangzhen)",
    ),
    WeaponEntry("Goldblaze", "phantom_edge", "Ranged", "Reward from Quick Hand Zhang's late request (Pangzhen)"),
    WeaponEntry("One-Eyed Bow", "phantom_edge", "Ranged", "Looted from the One-Eyed Archer (Meigu Lake)"),
    # --- Phantom Edges: Martial ---
    WeaponEntry(
        "Hunter's Chain Sickle",
        "phantom_edge",
        "Martial",
        "Dropped by The Hunt, Hunter of the Order (Weeping Creek Valley)",
        notes="Exploration tool: grapple",
    ),
    WeaponEntry("Thunder Spear", "phantom_edge", "Martial", "Looted from Chang Hong, the Thunder Spear (Pangzhen)"),
    WeaponEntry(
        "Loong Trident",
        "phantom_edge",
        "Martial",
        "Looted from You Loong (Frenzied rematch, Meigu Lake)",
    ),
    WeaponEntry("Flying Guillotine", "phantom_edge", "Martial", "Late-game progression"),
    WeaponEntry("Ink Cut", "phantom_edge", "Martial", "Reward for 'Hero's Lament' (Mountain of Imprisonment)"),
    # --- Phantom Edges: Summoning ---
    WeaponEntry("Kuye Temple Prayer Beads", "phantom_edge", "Summoning", "Looted from Master Bi Hai (Village of Lu)"),
    WeaponEntry("Puppeteer's Bell", "phantom_edge", "Summoning", "Looted from Dusk, the Puppeteer (Village of Lu)"),
    WeaponEntry("Swordsman's Summon", "phantom_edge", "Summoning", "Found in Mandate Encampment"),
    WeaponEntry(
        "Inanis' Radiant Fan",
        "phantom_edge",
        "Summoning",
        "Dropped by Huangxing, The Kunlun Renegade (Mount Soulrend)",
    ),
    # --- Phantom Edges: Artifice ---
    WeaponEntry("Bastion", "phantom_edge", "Artifice", "Looted from Zhuo Bi, the Gatekeeper (Village of Lu)"),
    WeaponEntry(
        "Heartrend Pipa",
        "phantom_edge",
        "Artifice",
        "Looted from Yuzan No. 3 Musician Puppet (Village of Lu)",
        notes="Upgrades into Illusory Pipa",
    ),
    WeaponEntry(
        "Illusory Pipa",
        "phantom_edge",
        "Artifice",
        "Present Myst with all 3 Pipa pieces (Head, Backplate, Strings)",
    ),
    WeaponEntry(
        "Flaming Mane",
        "phantom_edge",
        "Artifice",
        "Bring Dormant Flaming Mane to Lei Dang (Pangzhen)",
        notes="Exploration tool: burns brambles",
    ),
)


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def search_weapon_catalog(
    slot_type: str | None = None,
    archetype: str | None = None,
    query: str | None = None,
) -> dict[str, Any]:
    """Filter the built-in Phantom Blade Zero weapon catalog."""
    st_filter = slot_type.strip().lower() if slot_type else None
    arch_filter = archetype.strip().lower() if archetype else None
    q_filter = query.strip().lower() if query else None

    matched: list[dict[str, Any]] = []
    for entry in WEAPON_CATALOG:
        if st_filter and entry.slot_type.lower() != st_filter:
            continue
        if arch_filter and arch_filter not in entry.archetype.lower():
            continue
        if q_filter:
            haystack = f"{entry.name} {entry.archetype} {entry.source} {entry.notes}".lower()
            if q_filter not in haystack:
                continue
        matched.append(asdict(entry))

    primary_count = sum(1 for w in matched if w["slot_type"] == "primary")
    edge_count = sum(1 for w in matched if w["slot_type"] == "phantom_edge")
    return {
        "total_catalog_size": len(WEAPON_CATALOG),
        "matched_count": len(matched),
        "primary_count": primary_count,
        "phantom_edge_count": edge_count,
        "weapons": matched,
    }


def diff_owned_weapons(owned_names_or_ids: list[str]) -> dict[str, Any]:
    """Cross-reference live owned item names/IDs against the PBZ weapon catalog."""
    norm_owned = {_normalize(s) for s in owned_names_or_ids if s}
    owned: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []

    for entry in WEAPON_CATALOG:
        norm_name = _normalize(entry.name)
        is_owned = any(norm_name == cand or (len(norm_name) >= 5 and norm_name in cand) for cand in norm_owned)
        target = owned if is_owned else missing
        target.append(asdict(entry))

    return {
        "catalog_total": len(WEAPON_CATALOG),
        "owned_matched_count": len(owned),
        "missing_count": len(missing),
        "owned": owned,
        "missing": missing,
    }


# ---------------------------------------------------------------------------
# PBZMapMarkers data.lua parser (offline collectible coordinate database)
# ---------------------------------------------------------------------------
COLLECTIBLE_SECTIONS = (
    "materials",
    "letters",
    "questitems",
    "dust",
    "carvings",
    "talismans",
    "treasures",
)

_ENTRY_RE = re.compile(
    r'\{"([^"]+)","([^"]+)",(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?),"([^"]*)","([^"]*)"'
)

_CONTAINER_LABEL = {
    "c": "chest",
    "b": "ground",
}


def load_map_collectibles(data_lua_path: Path) -> list[dict[str, Any]]:
    """Parse collectible entries from PBZMapMarkers/Scripts/data.lua."""
    if not data_lua_path.exists():
        return []

    text = data_lua_path.read_text(encoding="utf-8", errors="replace")
    entries: list[dict[str, Any]] = []

    for line in text.splitlines():
        section = None
        for sec in COLLECTIBLE_SECTIONS:
            if line.startswith(f"{sec} = {{"):
                section = sec
                break
        if section is None:
            continue

        for m in _ENTRY_RE.finditer(line):
            map_id, actor_id, xs, ys, zs, item_spec, ctype = m.groups()
            entries.append(
                {
                    "category": section,
                    "map": map_id,
                    "actor_id": actor_id,
                    "location": {"x": float(xs), "y": float(ys), "z": float(zs)},
                    "items": item_spec,
                    "container": _CONTAINER_LABEL.get(ctype, ctype or "unknown"),
                }
            )
    return entries


def search_collectibles(
    data_lua_path: Path,
    map_name: str | None = None,
    category: str | None = None,
    query: str | None = None,
    near: tuple[float, float, float] | None = None,
    limit: int = 25,
) -> dict[str, Any]:
    """Search PBZMapMarkers collectible data with optional 3D distance sorting."""
    if not data_lua_path.exists():
        return {
            "available": False,
            "data_path": str(data_lua_path),
            "error": "PBZMapMarkers data.lua not found. Install PBZMapMarkers mod or pass a custom path.",
            "items": [],
        }

    all_entries = load_map_collectibles(data_lua_path)
    map_f = map_name.strip().lower() if map_name else None
    cat_f = category.strip().lower() if category else None
    q_f = query.strip().lower() if query else None

    filtered: list[dict[str, Any]] = []
    maps_available: dict[str, int] = {}
    categories_available: dict[str, int] = {}

    for e in all_entries:
        maps_available[e["map"]] = maps_available.get(e["map"], 0) + 1
        categories_available[e["category"]] = categories_available.get(e["category"], 0) + 1

        if map_f and map_f not in e["map"].lower():
            continue
        if cat_f and e["category"].lower() != cat_f:
            continue
        if q_f:
            hay = f"{e['items']} {e['actor_id']} {e['map']} {e['category']} {e['container']}".lower()
            if q_f not in hay:
                continue

        item = dict(e)
        if near is not None:
            dx = e["location"]["x"] - near[0]
            dy = e["location"]["y"] - near[1]
            dz = e["location"]["z"] - near[2]
            item["distance"] = round(math.sqrt(dx * dx + dy * dy + dz * dz), 2)
        filtered.append(item)

    if near is not None:
        filtered.sort(key=lambda it: it["distance"])

    cap = max(1, min(limit, 100))
    return {
        "available": True,
        "data_path": str(data_lua_path),
        "total_database_entries": len(all_entries),
        "matched_count": len(filtered),
        "returned_count": min(len(filtered), cap),
        "near": {"x": near[0], "y": near[1], "z": near[2]} if near is not None else None,
        "maps_summary": dict(sorted(maps_available.items())),
        "categories_summary": dict(sorted(categories_available.items())),
        "items": filtered[:cap],
    }
