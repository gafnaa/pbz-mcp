# Phantom Blade Zero (PBZ) MCP Server

A Python **FastMCP** server paired with a lightweight **UE4SS Lua** live state bridge (`PBZMcpBridge`) for single-player **Phantom Blade Zero** on PC.

## Architecture

```
Antigravity <--(stdio MCP)--> pbz-mcp (Python FastMCP) <--(atomic JSON IPC)--> PBZMcpBridge (UE4SS Lua in PBZ.exe)
```

- **UE4SS Lua Mod (`ue4ss_mod/PBZMcpBridge`)**:
  - Writes a lightweight live telemetry snapshot every `500ms` to `Mods\PBZMcpBridge\ipc\state.json`.
  - Polls `Mods\PBZMcpBridge\ipc\cmd.json` every `100ms` for on-demand RPC queries/commands and writes `res_<id>.json`.
  - Zero external DLL dependencies (pure Lua 5.4 JSON codec + built-in UE4SS APIs).
  - Uses Phantom Blade Zero's actual UE5 subsystems (`BasicAttributeSet`, `PBZBackPackSubsystem`, `PBZGameSystem`, `PBZBlueprintFunctionLibrary`, combat ability hooks).

- **Python MCP Server (`src/pbz_mcp`)**:
  - Live tools: `pbz_ping`, `pbz_get_state`, `pbz_get_attributes`, `pbz_get_nearby_actors`, `pbz_find_objects`, `pbz_inspect_object`, `pbz_get_item_info`, `pbz_get_inventory`, `pbz_check_items_owned`, `pbz_get_combat_log`, `pbz_exec_console_command`, `pbz_set_time_dilation`, `pbz_teleport_player`.
  - Offline / tracker & manager tools: `pbz_status`, `pbz_weapon_catalog`, `pbz_find_collectibles`, `pbz_read_ue4ss_log`, `pbz_list_mods`, `pbz_set_mod_enabled`, `pbz_list_mod_configs`, `pbz_read_mod_config`, `pbz_update_mod_config`, `pbz_list_saves`, `pbz_backup_saves`, `pbz_list_backups`, `pbz_restore_backup`, `pbz_launch_game`, `pbz_close_game`, `pbz_diagnose_crashes`.
  - MCP Resource: `pbz://state/latest`.

## Setup & Usage

1. Install / update the UE4SS Lua mod into your PBZ folder:
   ```powershell
   .\install_mod.ps1
   ```
2. Run tests:
   ```powershell
   uv run pytest
   ```
3. Launch **Phantom Blade Zero** via Steam. Check `UE4SS.log` (or call `pbz_read_ue4ss_log`) for `[PBZMcpBridge] starting v0.1.0`.
4. Reload MCP servers in Antigravity (**Additional Options (...) > MCP Servers**) and call `pbz_status` or `pbz_get_state`.

## Environment Overrides

- `PBZ_GAME_DIR`: Override game root (defaults to auto-detected `E:\SteamLibrary\steamapps\common\PBZ`).
- `PBZ_IPC_DIR`: Override IPC directory.
- `PBZ_RPC_TIMEOUT`: RPC timeout in seconds (default `5.0`).
