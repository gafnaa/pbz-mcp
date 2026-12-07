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
    internal_id: str | None = None
    is_soul_tempered_variant: bool = False


WEAPON_CATALOG: tuple[WeaponEntry, ...] = (
    # --- Primary Weapons: One-Handed ---
    WeaponEntry("Wooden Sanguine", "primary", "One-Handed", "Story / Tutorial reward", internal_id="WoodenSwordHun"),
    WeaponEntry("Sanguine", "primary", "One-Handed", "Default starting blade", internal_id="Tang"),
    WeaponEntry(
        "Jagged Steel",
        "primary",
        "One-Handed",
        "Dropped by Jagged Steel, the Frenzied Brute",
        internal_id="IronBlade",
    ),
    WeaponEntry(
        "Tianxuan Bronze Sword",
        "primary",
        "One-Handed",
        "World exploration / progression",
        internal_id="RenOuQingTongJian",
    ),
    WeaponEntry(
        "The Fanatic's Broken Blade",
        "primary",
        "One-Handed",
        "Looted from Hua Qianxiao, the Sword Fanatic",
        internal_id="ChiZheCanJian",
    ),
    WeaponEntry(
        "The Fanatic's Drunken Sword",
        "primary",
        "One-Handed",
        "Soul-Tempered via Myst in Pangzhen",
        notes="Soul-Tempered variant of The Fanatic's Broken Blade",
        internal_id="ChiZheCanJian",
        is_soul_tempered_variant=True,
    ),
    WeaponEntry(
        "Wild Oriole Sword",
        "primary",
        "One-Handed",
        "World exploration / progression",
        internal_id="YuuBlade",
    ),
    WeaponEntry(
        "Tianmiao Wild Oriole Sword",
        "primary",
        "One-Handed",
        "Soul-Tempered via Myst in Pangzhen",
        notes="Soul-Tempered variant of Wild Oriole Sword",
        internal_id="YuuBlade",
        is_soul_tempered_variant=True,
    ),
    WeaponEntry(
        "Soft Snake Sword",
        "primary",
        "One-Handed",
        "World exploration / progression",
        internal_id="SlitheringSword",
    ),
    WeaponEntry(
        "Freezing Chaos",
        "primary",
        "One-Handed",
        "World exploration / progression",
        internal_id="LuanYing",
    ),
    WeaponEntry(
        "Infernal Rouge",
        "primary",
        "One-Handed",
        "Soul-Tempered via Myst in Pangzhen",
        notes="Soul-Tempered variant of Sanguine",
        internal_id="Tang",
        is_soul_tempered_variant=True,
    ),
    WeaponEntry("Aureate", "primary", "One-Handed", "World exploration / progression", internal_id="ZiMingJian"),
    # --- Primary Weapons: Dual-Wield ---
    WeaponEntry("Sanguine Twin", "primary", "Dual-Wield", "Found in Weeping Creek Valley", internal_id="Double"),
    WeaponEntry(
        "Shadowless Edge",
        "primary",
        "Dual-Wield",
        "Soul-Tempered via Myst in Pangzhen",
        notes="Soul-Tempered variant of Sanguine Twin",
        internal_id="Double",
        is_soul_tempered_variant=True,
    ),
    WeaponEntry(
        "White Serpent & Crimson Viper",
        "primary",
        "Dual-Wield",
        "Looted from Bai Chilian, Lady of the Twin Serpents",
        internal_id="SnakeDual",
    ),
    WeaponEntry(
        "Fiend Saws",
        "primary",
        "Dual-Wield",
        "Looted from Mu Xiaokui, Young Mistress of the Order",
        notes="Missable via secret phase",
    ),
    WeaponEntry("Parting Hooks", "primary", "Dual-Wield", "World exploration / progression", internal_id="DualHook"),
    WeaponEntry(
        "Baishan Stormswords",
        "primary",
        "Dual-Wield",
        "World exploration / progression",
        internal_id="BaiShanShuangJian",
    ),
    WeaponEntry(
        "Sundering Dual Axes",
        "primary",
        "Dual-Wield",
        "World exploration / progression",
        internal_id="TianShaShuangYue",
    ),
    WeaponEntry(
        "Seamless Death",
        "primary",
        "Dual-Wield",
        "World exploration / progression",
        internal_id="JadeDualChakram",
    ),
    WeaponEntry(
        "The Lady's Fan",
        "primary",
        "Dual-Wield",
        "World exploration / progression",
        internal_id="FangHuaXieShan",
    ),
    # --- Primary Weapons: Two-Handed ---
    WeaponEntry("Sanguine Reach", "primary", "Two-Handed", "Early story / exploration", internal_id="Long"),
    WeaponEntry(
        "Scarlet Wraithblade",
        "primary",
        "Two-Handed",
        "Dropped by Hua, Deadly Betrothed",
        internal_id="GuiTouBlade",
    ),
    WeaponEntry(
        "Outlaw Warblade",
        "primary",
        "Two-Handed",
        "Looted from Jing Ye, The Outlaw",
        internal_id="ZhanMaBlade",
    ),
    WeaponEntry("Armybreaker", "primary", "Two-Handed", "World exploration / progression", internal_id="PoJun"),
    WeaponEntry(
        "Blazing Edge",
        "primary",
        "Two-Handed",
        "Soul-Tempered via Myst in Pangzhen",
        notes="Soul-Tempered variant of Sanguine Reach",
        internal_id="Long",
        is_soul_tempered_variant=True,
    ),
    WeaponEntry("Juggernaut", "primary", "Two-Handed", "World exploration / progression", internal_id="HorizontalBlade"),
    WeaponEntry(
        "Crescent Blade",
        "primary",
        "Two-Handed",
        "World exploration / progression",
        internal_id="RenOuYanYueDao",
    ),
    WeaponEntry("Bonesaw", "primary", "Two-Handed", "World exploration / progression", internal_id="Jigsaw"),
    WeaponEntry("Whiteshadow", "primary", "Two-Handed", "World exploration / progression", internal_id="BaiYing"),
    # --- Phantom Edges: Destructive ---
    WeaponEntry(
        "Dread Axe",
        "phantom_edge",
        "Destructive",
        "Dropped by Peng Meng, The Axemaster (Weeping Creek Valley)",
        notes="Exploration tool: breaks iron chains",
        internal_id="BrutalAxe",
    ),
    WeaponEntry(
        "Iron Gauntlets",
        "phantom_edge",
        "Destructive",
        "Looted from Stone Hand Iron Fever (Crimson Forest)",
        internal_id="TieGongZhuQuanTao",
    ),
    WeaponEntry(
        "Fire Meteor",
        "phantom_edge",
        "Destructive",
        "Looted from Blaze, Shadow Warden Captain (Pangzhen)",
        internal_id="HuoLiuXing",
    ),
    WeaponEntry(
        "Wolfjaw",
        "phantom_edge",
        "Destructive",
        "Looted from Wu Xuan, the Fallen General (Pangzhen)",
        internal_id="TanLang",
    ),
    WeaponEntry(
        "Bashpole",
        "phantom_edge",
        "Destructive",
        "Looted from Wan Jun, the Coppermaul (Mandate Encampment)",
        internal_id="JinGua",
    ),
    WeaponEntry("War Wagon", "phantom_edge", "Destructive", "Given by Old Man Gen (Meigu Lake)"),
    WeaponEntry(
        "Tiger Cannon",
        "phantom_edge",
        "Destructive",
        "Dropped by Lei Dang (Mirage Estate)",
        notes="Exploration tool: breaks weakened stone walls",
        internal_id="TigerCannon",
    ),
    # --- Phantom Edges: Ranged ---
    WeaponEntry(
        "Feather Bow",
        "phantom_edge",
        "Ranged",
        "Reward for 'Purge the Sect' quest (Weeping Creek Valley)",
        notes="Exploration tool: shoots bow targets and hanging objects",
        internal_id="UnnamedBow",
    ),
    WeaponEntry(
        "Flying Dagger",
        "phantom_edge",
        "Ranged",
        "Reward from Quick Hand Zhang (Crimson Forest)",
        internal_id="MiaoShouFeiDao",
    ),
    WeaponEntry(
        "You Loong's Deluge",
        "phantom_edge",
        "Ranged",
        "Looted from You Loong, Leader of the Blackwater Crew (Pangzhen)",
        internal_id="YouLongTou",
    ),
    WeaponEntry("Goldblaze", "phantom_edge", "Ranged", "Reward from Quick Hand Zhang's late request (Pangzhen)"),
    WeaponEntry(
        "One-Eyed Bow",
        "phantom_edge",
        "Ranged",
        "Looted from the One-Eyed Archer (Meigu Lake)",
        internal_id="DuYanGong",
    ),
    # --- Phantom Edges: Martial ---
    WeaponEntry(
        "Hunter's Chain Sickle",
        "phantom_edge",
        "Martial",
        "Dropped by The Hunt, Hunter of the Order (Weeping Creek Valley)",
        notes="Exploration tool: grapple",
        internal_id="ShachiHook",
    ),
    WeaponEntry(
        "Thunder Spear",
        "phantom_edge",
        "Martial",
        "Looted from Chang Hong, the Thunder Spear (Pangzhen)",
        internal_id="ThunderSpear",
    ),
    WeaponEntry(
        "Loong Trident",
        "phantom_edge",
        "Martial",
        "Looted from You Loong (Frenzied rematch, Meigu Lake)",
        internal_id="YouLongCha",
    ),
    WeaponEntry(
        "Flying Guillotine",
        "phantom_edge",
        "Martial",
        "Late-game progression",
        internal_id="XueDiZi",
    ),
    WeaponEntry("Ink Cut", "phantom_edge", "Martial", "Reward for 'Hero's Lament' (Mountain of Imprisonment)"),
    # --- Phantom Edges: Summoning ---
    WeaponEntry(
        "Kuye Temple Prayer Beads",
        "phantom_edge",
        "Summoning",
        "Looted from Master Bi Hai (Village of Lu)",
        internal_id="KuYeSiZhuChuan",
    ),
    WeaponEntry(
        "Puppeteer's Bell",
        "phantom_edge",
        "Summoning",
        "Looted from Dusk, the Puppeteer (Village of Lu)",
        internal_id="CaoOuSiXian",
    ),
    WeaponEntry(
        "Swordsman's Summon",
        "phantom_edge",
        "Summoning",
        "Found in Mandate Encampment",
        internal_id="JianKeZhaoJiLing",
    ),
    WeaponEntry(
        "Inanis' Radiant Fan",
        "phantom_edge",
        "Summoning",
        "Dropped by Huangxing, The Kunlun Renegade (Mount Soulrend)",
        internal_id="XuKongHuaShan",
    ),
    # --- Phantom Edges: Artifice ---
    WeaponEntry(
        "Bastion",
        "phantom_edge",
        "Artifice",
        "Looted from Zhuo Bi, the Gatekeeper (Village of Lu)",
        internal_id="ZhuoBiDun",
    ),
    WeaponEntry(
        "Heartrend Pipa",
        "phantom_edge",
        "Artifice",
        "Looted from Yuzan No. 3 Musician Puppet (Village of Lu)",
        notes="Upgrades into Illusory Pipa",
        internal_id="CuiXinPiPa",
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
        internal_id="LionHead",
    ),
)

_BY_INTERNAL_ID: dict[tuple[str, bool], WeaponEntry] = {}
for _w in WEAPON_CATALOG:
    if _w.internal_id:
        _BY_INTERNAL_ID[(_w.internal_id.lower(), _w.is_soul_tempered_variant)] = _w


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def resolve_weapon_entry(
    item_id: str,
    item_name: str | None = None,
    soul_tempered: bool | None = None,
) -> WeaponEntry | None:
    """Resolve an internal PBZ weapon ID (and optional Soul-Tempered flag) to its catalog WeaponEntry."""
    key = item_id.strip().lower()
    if soul_tempered is True and (key, True) in _BY_INTERNAL_ID:
        return _BY_INTERNAL_ID[(key, True)]
    if (key, False) in _BY_INTERNAL_ID:
        return _BY_INTERNAL_ID[(key, False)]
    if (key, True) in _BY_INTERNAL_ID:
        return _BY_INTERNAL_ID[(key, True)]

    if item_name:
        norm = _normalize(item_name)
        for entry in WEAPON_CATALOG:
            if _normalize(entry.name) == norm:
                return entry
    return None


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
            haystack = (
                f"{entry.name} {entry.internal_id or ''} {entry.archetype} {entry.source} {entry.notes}"
            ).lower()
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


def diff_owned_weapons(
    owned_names_or_ids: list[str],
    soul_tempered_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Cross-reference live/cached owned item names and internal IDs against the PBZ weapon catalog."""
    raw_lower = {s.strip().lower() for s in owned_names_or_ids if s}
    norm_owned = {_normalize(s) for s in owned_names_or_ids if s}
    st_lower = {s.strip().lower() for s in (soul_tempered_ids or set()) if s}

    owned: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []

    for entry in WEAPON_CATALOG:
        norm_name = _normalize(entry.name)
        name_match = any(norm_name == cand or (len(norm_name) >= 5 and norm_name in cand) for cand in norm_owned)

        id_match = False
        if entry.internal_id:
            eid = entry.internal_id.lower()
            if entry.is_soul_tempered_variant:
                # Only count Soul-Tempered variant as owned via ID when soul_tempered=True was observed
                id_match = eid in st_lower
            else:
                id_match = eid in raw_lower

        target = owned if (name_match or id_match) else missing
        target.append(asdict(entry))

    return {
        "catalog_total": len(WEAPON_CATALOG),
        "owned_matched_count": len(owned),
        "missing_count": len(missing),
        "owned": owned,
        "missing": missing,
    }


def enrich_weapons_list(
    raw_items: list[dict[str, Any]],
    default_slot_type: str,
) -> list[dict[str, Any]]:
    """Enrich raw MainWeaponInfos / ShaqiWeaponInfos entries with English names, archetype, level, and soul_tempered."""
    enriched: list[dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("id") or "")
        raw_name = str(item.get("name") or item_id)
        soul_tempered = item.get("soul_tempered")
        level = item.get("level")
        entry = resolve_weapon_entry(item_id, raw_name, soul_tempered=soul_tempered)
        enriched.append(
            {
                "id": item_id,
                "name": entry.name if entry else raw_name,
                "slot_type": entry.slot_type if entry else default_slot_type,
                "archetype": entry.archetype if entry else "Unknown",
                "level": level,
                "soul_tempered": soul_tempered,
                "notes": entry.notes if entry else "",
            }
        )
    return enriched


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
