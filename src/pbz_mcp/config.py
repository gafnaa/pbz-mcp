"""Path resolution and configuration for Phantom Blade Zero MCP server."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_GAME_CANDIDATES = (
    Path(r"E:\SteamLibrary\steamapps\common\PBZ"),
    Path(r"D:\SteamLibrary\steamapps\common\PBZ"),
    Path(r"C:\Program Files (x86)\Steam\steamapps\common\PBZ"),
    Path(r"C:\Program Files\Steam\steamapps\common\PBZ"),
    Path(r"F:\SteamLibrary\steamapps\common\PBZ"),
)


@dataclass(frozen=True)
class PBZConfig:
    game_dir: Path
    exe_path: Path
    ue4ss_dir: Path
    mods_dir: Path
    bridge_mod_dir: Path
    ipc_dir: Path
    ue4ss_log: Path
    saves_dir: Path
    saved_root: Path
    rpc_timeout_sec: float = 5.0
    stale_after_sec: float = 5.0


def detect_game_dir() -> Path:
    env_dir = os.environ.get("PBZ_GAME_DIR")
    if env_dir:
        return Path(env_dir)
    for candidate in DEFAULT_GAME_CANDIDATES:
        if candidate.exists():
            return candidate
    return DEFAULT_GAME_CANDIDATES[0]


def load_config() -> PBZConfig:
    game_dir = detect_game_dir()
    platform_dir = game_dir / "platform" / "steam"
    ue4ss_dir = Path(os.environ.get("PBZ_UE4SS_DIR", str(platform_dir / "ue4ss")))
    mods_dir = ue4ss_dir / "Mods"
    bridge_mod_dir = mods_dir / "PBZMcpBridge"
    ipc_dir = Path(os.environ.get("PBZ_IPC_DIR", str(bridge_mod_dir / "ipc")))
    saved_root = game_dir / "ProjectPBZ" / "Saved"
    timeout = float(os.environ.get("PBZ_RPC_TIMEOUT", "5.0"))
    stale = float(os.environ.get("PBZ_STALE_AFTER", "5.0"))
    return PBZConfig(
        game_dir=game_dir,
        exe_path=platform_dir / "PBZ.exe",
        ue4ss_dir=ue4ss_dir,
        mods_dir=mods_dir,
        bridge_mod_dir=bridge_mod_dir,
        ipc_dir=ipc_dir,
        ue4ss_log=ue4ss_dir / "UE4SS.log",
        saves_dir=saved_root / "SaveGames",
        saved_root=saved_root,
        rpc_timeout_sec=timeout,
        stale_after_sec=stale,
    )
