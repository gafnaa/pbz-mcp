# Phantom Blade Zero MCP Server (`pbz-mcp`)

[![CI](https://github.com/gafnaa/pbz-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/gafnaa/pbz-mcp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](https://www.python.org/)

A **Model Context Protocol (MCP)** server for **Phantom Blade Zero** on PC, paired with a zero-dependency **UE4SS Lua** live state bridge (`PBZMcpBridge`).

Connect your AI assistant (Antigravity, Claude Desktop, Cursor, or any stdio MCP client) directly to single-player Phantom Blade Zero to read live character stats, inspect Unreal Engine 5 objects, track missing weapons & collectibles, manage UE4SS mods/configs, back up saves, and diagnose crashes.

---

## Architecture

```text
MCP Client (Antigravity / Claude / Cursor)
   │  JSON-RPC over stdio
   ▼
pbz-mcp (Python MCP SDK v2)
   ├── Offline tools (saves, backups, UE4SS mods/configs, crash dumps, weapon catalog, PBZMapMarkers DB)
   └── Atomic JSON IPC (Mods\PBZMcpBridge\ipc\state.json, cmd.json, res_<id>.json)
          ▼
PBZMcpBridge (Pure Lua 5.4 UE4SS mod inside PBZ.exe)
   └── Live UE5 hooks & readers (BasicAttributeSet, PBZBackPackSubsystem, PBZGameSystem, combat hooks)
```

---

## Prerequisites

- **Windows PC** with **Phantom Blade Zero** installed (Steam layout `...\steamapps\common\PBZ\platform\steam\PBZ.exe`).
- **UE4SS** (PBZ-compatible build) installed beside `PBZ.exe` (`platform\steam\dwmapi.dll` + `platform\steam\ue4ss\`).
- **Python 3.11+** and **[uv](https://docs.astral.sh/uv/)**.
- *(Optional)* **PBZMapMarkers** UE4SS mod if you want to query the 1,300+ collectible coordinates via `pbz_find_collectibles`.

---

## Installation

### 1. Clone & install Python dependencies

```powershell
git clone https://github.com/gafnaa/pbz-mcp.git
cd pbz-mcp
uv sync --extra dev
```

### 2. Install the UE4SS Lua Bridge Mod

```powershell
.\install_mod.ps1 -GameDir "E:\SteamLibrary\steamapps\common\PBZ"
```

*(Replace `-GameDir` with your actual Steam library path if different.)*

This installs `enabled.txt`, `Scripts\main.lua`, `Scripts\json.lua`, and the `ipc\` folder into:
`<GameDir>\platform\steam\ue4ss\Mods\PBZMcpBridge\`.

### 3. Configure Your MCP Client

#### Antigravity (`~/.gemini/config/mcp_config.json`)

```json
{
  "mcpServers": {
    "phantom-blade-zero": {
      "command": "E:\\Projects\\pbz-mcp\\.venv\\Scripts\\pbz-mcp.exe",
      "args": [],
      "env": {
        "PBZ_GAME_DIR": "E:\\SteamLibrary\\steamapps\\common\\PBZ"
      }
    }
  }
}
```

#### Claude Desktop (`%APPDATA%\Claude\claude_desktop_config.json`) or Cursor (`.cursor/mcp.json`)

Use the exact same `"phantom-blade-zero"` entry under `"mcpServers"`, pointing `"command"` to your cloned `.venv\Scripts\pbz-mcp.exe` path.

---

## Example Prompts

Once connected, just talk naturally to your assistant:

### Live Gameplay & UE5 Inspection *(requires `PBZ.exe` running)*
- *"Check PBZ status and ping the live UE4SS bridge."*
- *"Show my current HP, level, coordinates, equipped accessories, and NG+ cycle."*
- *"Dump all active Gameplay Ability System attributes on my character."*
- *"List all nearby enemies/bosses within 3000 units along with their remaining HP."*
- *"Show the last 20 attacks and Sha-Chi skills from my combat log."*
- *"Inspect the `player` object and list all its UProperties."*
- *"Set game speed to 0.5x slow motion"* / *"Reset time dilation back to 1.0."*
- *"Run UE5 console command `stat fps`."*

### Weapons, Inventory & Collectibles
- *"List all Dual-Wield Primary Weapons and exploration Phantom Edges."* *(works offline)*
- *"Read my live inventory and tell me which weapons from the catalog I am still missing."* *(live)*
- *"Find all treasures and letters in `PangZhen`."* *(offline with `PBZMapMarkers`)*
- *"Show the 10 nearest collectibles to my current in-game position."* *(live + `PBZMapMarkers`)*

### Offline Save, Mod & Crash Management *(works without launching the game)*
- *"Back up my PBZ saves right now with label `before-you-loong`."*
- *"List my save backups and restore `20261206_102000_before-you-loong`."*
- *"List all installed UE4SS mods and disable `SnappyControls`."*
- *"List all mod config files and show `KairosFeel` settings."*
- *"Launch Phantom Blade Zero and wait up to 30 seconds for the bridge to connect."*
- *"Diagnose recent UE4SS crashes and group log errors/slow ticks by mod."*

---

## Tool Reference (34 Tools + 2 Resources)

### Live Game State & UE5 Introspection
| Tool | Description |
| :--- | :--- |
| `pbz_ping` | Ping the in-game UE4SS bridge and measure round-trip latency + combat hook count. |
| `pbz_get_state` | Live player & world state (level, NG+ cycle, position/rotation/velocity, HP, attributes, accessories, recent combat). |
| `pbz_get_attributes` | Dynamically enumerate all `AttributeSet` objects and values on the player's `AbilitySystemComponent`. |
| `pbz_get_nearby_actors` | Find nearby actors (`Character`, `Pawn`, etc.) sorted by distance with optional live HP. |
| `pbz_find_objects` | Search loaded UE5 objects by class name and optional name substring. |
| `pbz_inspect_object` | Inspect `player`, `controller`, `world`, `asc`, `backpack`, or any UE path; read properties or list UProperties. |
| `pbz_get_item_info` | Resolve localized item name & description from `PBZBackPackSubsystem` by item ID. |
| `pbz_get_weapons` | List owned Primary Weapons & Phantom Edges with upgrade `level`, `soul_tempered` (`bAlreadySnapSoul`) status, English names, and missing catalog weapons (live or offline cache). |
| `pbz_get_loadout` | Show equipped Primary Weapons, Phantom Edges, Accessories, and Gourd/Medicine levels (live or offline cache). |
| `pbz_material_tracker` | Track upgrade material stock (`Weapon_Material_*`, `Ac_Material_*`, `Medi_Material_*`, Reforge) paired with `PBZMapMarkers` farming locations (offline or sorted by live position). |
| `pbz_get_inventory` | Dump owned weapons, accessories, and backpack containers with missing-weapon catalog diff (auto-falls back to `inventory_cache.json` offline!). |
| `pbz_check_items_owned` | Check ownership of specific internal item IDs in `PBZBackPackSubsystem` (live or offline cache). |
| `pbz_get_combat_log` | Retrieve the recent ring buffer of local player attack & Sha-Chi/Combat Art activations. |

### Single-Player Controls
| Tool | Description |
| :--- | :--- |
| `pbz_exec_console_command` | Execute a UE5 console command via `KismetSystemLibrary:ExecuteConsoleCommand`. |
| `pbz_set_time_dilation` | Adjust global game speed (`0.05`–`5.0`, `1.0` = normal). |
| `pbz_teleport_player` | Teleport the player pawn to `(x, y, z)` coordinates. |

### Offline Catalog, Collectibles, Saves, Mods & Diagnostics
| Tool | Description |
| :--- | :--- |
| `pbz_status` | Check `PBZ.exe` process status, UE4SS/mod install state, and live heartbeat freshness. |
| `pbz_weapon_catalog` | Search the built-in catalog of 30 Primary Weapons & 25 Phantom Edges offline. |
| `pbz_find_collectibles` | Search `PBZMapMarkers/Scripts/data.lua` collectibles by map, category, query, or 3D distance. |
| `pbz_list_saves` | List Phantom Blade Zero save and settings files with sizes and timestamps. |
| `pbz_backup_saves` | Create a timestamped backup (`SaveGames/` + `*.sav`) with SHA-256 metadata. |
| `pbz_list_backups` | List all backups in `ProjectPBZ\Saved\PBZMcpBackups`. |
| `pbz_restore_backup` | Restore a backup safely (blocked while `PBZ.exe` is running; auto-creates `auto-pre-restore` backup). |
| `pbz_list_mods` | List installed UE4SS mods and their enabled status. |
| `pbz_set_mod_enabled` | Toggle a UE4SS mod on/off via `mods.txt` or `enabled.txt`. |
| `pbz_audit_mod_zip` | Audit a Nexus mod ZIP before installing (detects `.pak` stock `.js` overrides, loader DLL overwrites, and layout). |
| `pbz_install_mod_zip` | Safely extract a mod ZIP to its normalized target folders, skipping bundled loader DLLs and auto-creating `enabled.txt`. |
| `pbz_list_mod_configs` | Discover readable UE4SS, mod, and ReShade configuration files. |
| `pbz_read_mod_config` | Read a config file strictly scoped inside the PBZ install directory. |
| `pbz_update_mod_config` | Update a config file with path-traversal protection and automatic `.bak` backup. |
| `pbz_launch_game` | Launch `PBZ.exe` (skipping if already running) with optional wait for bridge readiness. |
| `pbz_close_game` | Close `PBZ.exe` cleanly (or forcefully with `force=True`). |
| `pbz_read_ue4ss_log` | Read the tail of `UE4SS.log` with optional substring filter. |
| `pbz_diagnose_crashes` | Inspect `crash_*.dmp` dumps and group `UE4SS.log` errors/slow ticks by mod. |

**MCP Resources:**
- `pbz://state/latest` — latest periodic `state.json` snapshot.
- `pbz://inventory/latest` — latest auto-persisted `inventory_cache.json` snapshot (updated automatically every 10s while in-world so weapons & items can be queried offline!).

---

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `PBZ_GAME_DIR` | Auto-detected (`E:\SteamLibrary\...`, `D:\...`, `C:\...`) | Root Phantom Blade Zero install folder. |
| `PBZ_UE4SS_DIR` | `<PBZ_GAME_DIR>\platform\steam\ue4ss` | UE4SS directory override. |
| `PBZ_IPC_DIR` | `<PBZ_UE4SS_DIR>\Mods\PBZMcpBridge\ipc` | IPC exchange directory override. |
| `PBZ_RPC_TIMEOUT` | `5.0` | Live RPC timeout in seconds. |
| `PBZ_STALE_AFTER` | `5.0` | Seconds before `state.json` is considered stale. |

---

## Development & Testing

```powershell
# Run unit & mock-bridge test suite
uv run pytest -v

# Re-sync UE4SS Lua mod after editing ue4ss_mod/PBZMcpBridge/Scripts/main.lua
.\install_mod.ps1
```

## Safety & Disclaimer

- Intended strictly for **single-player** inspection, modding, and local save/config management. Does not bypass anti-cheat or DRM.
- Save restoration is blocked while `PBZ.exe` is running and automatically takes an `auto-pre-restore` snapshot first.
- Config read/write tools strictly reject paths escaping the PBZ directory and only permit config extensions (`.ini`, `.json`, `.txt`, `.cfg`, `.toml`).

## License

[MIT](LICENSE) © 2026 gafnaa
