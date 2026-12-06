"""Atomic file-based IPC client for the UE4SS PBZMcpBridge Lua mod."""

from __future__ import annotations

import datetime as dt
import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .config import PBZConfig


class BridgeError(RuntimeError):
    """Raised when the UE4SS live bridge cannot fulfill a request."""


class PBZBridgeClient:
    """Communicates with Mods\\PBZMcpBridge\\Scripts\\main.lua via atomic JSON files."""

    def __init__(self, config: PBZConfig) -> None:
        self._config = config
        self._lock = threading.Lock()

    @property
    def ipc_dir(self) -> Path:
        return self._config.ipc_dir

    @property
    def state_file(self) -> Path:
        return self.ipc_dir / "state.json"

    @property
    def inventory_cache_file(self) -> Path:
        return self.ipc_dir / "inventory_cache.json"

    @property
    def cmd_file(self) -> Path:
        return self.ipc_dir / "cmd.json"

    def _read_json_retry(self, path: Path, attempts: int = 6, delay: float = 0.015) -> dict[str, Any]:
        last_err: Exception | None = None
        for _ in range(attempts):
            try:
                raw = path.read_text(encoding="utf-8", errors="replace")
                if not raw.strip():
                    raise json.JSONDecodeError("empty file", raw, 0)
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise BridgeError(f"Expected JSON object in {path.name}, got {type(data).__name__}")
                return data
            except (PermissionError, FileNotFoundError, json.JSONDecodeError) as exc:
                last_err = exc
                time.sleep(delay)
        raise BridgeError(f"Failed to read {path}: {last_err}")

    def read_snapshot(self) -> dict[str, Any] | None:
        """Read the latest periodic telemetry snapshot written by UE4SS."""
        if not self.state_file.exists():
            return None
        try:
            data = self._read_json_retry(self.state_file)
        except BridgeError:
            return None
        mtime = self.state_file.stat().st_mtime
        age = max(0.0, time.time() - mtime)
        data["_snapshot_age_sec"] = round(age, 2)
        data["_snapshot_fresh"] = age <= self._config.stale_after_sec
        return data

    def read_inventory_cache(self) -> dict[str, Any] | None:
        """Read the latest persisted inventory snapshot written while playing in-world."""
        if not self.inventory_cache_file.exists():
            return None
        try:
            data = self._read_json_retry(self.inventory_cache_file)
        except BridgeError:
            return None
        mtime = self.inventory_cache_file.stat().st_mtime
        age = max(0.0, time.time() - mtime)
        data["_cache_age_sec"] = round(age, 2)
        data["_cached_at"] = dt.datetime.fromtimestamp(mtime).isoformat(timespec="seconds")
        return data

    def write_inventory_cache(self, data: dict[str, Any]) -> bool:
        """Atomically persist an inventory snapshot to inventory_cache.json."""
        try:
            self.ipc_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.ipc_dir / f"inventory_cache_{uuid.uuid4().hex[:8]}.tmp"
            clean = {k: v for k, v in data.items() if not k.startswith("_")}
            tmp.write_text(json.dumps(clean), encoding="utf-8")
            os.replace(tmp, self.inventory_cache_file)
            return True
        except OSError:
            return False

    def call(
        self,
        op: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Send an RPC command to the in-game UE4SS bridge and await its response."""
        if not self.ipc_dir.exists():
            raise BridgeError(
                f"IPC directory does not exist: {self.ipc_dir}. "
                "Install the PBZMcpBridge UE4SS mod first (run install_mod.ps1)."
            )

        wait_sec = timeout if timeout is not None else self._config.rpc_timeout_sec
        req_id = uuid.uuid4().hex[:12]
        res_file = self.ipc_dir / f"res_{req_id}.json"
        tmp_cmd = self.ipc_dir / f"cmd_{req_id}.tmp"

        payload = {
            "id": req_id,
            "op": op,
            "params": params or {},
        }

        with self._lock:
            start = time.perf_counter()
            try:
                tmp_cmd.write_text(json.dumps(payload), encoding="utf-8")
                os.replace(tmp_cmd, self.cmd_file)
            except OSError as exc:
                if tmp_cmd.exists():
                    tmp_cmd.unlink(missing_ok=True)
                raise BridgeError(f"Failed to write command file {self.cmd_file}: {exc}") from exc

            deadline = time.monotonic() + wait_sec
            while time.monotonic() < deadline:
                if res_file.exists():
                    try:
                        resp = self._read_json_retry(res_file)
                    finally:
                        res_file.unlink(missing_ok=True)
                    latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
                    if not resp.get("ok", False):
                        raise BridgeError(f"UE4SS bridge error in '{op}': {resp.get('error', 'unknown error')}")
                    return {
                        "ok": True,
                        "latency_ms": latency_ms,
                        "result": resp.get("result"),
                    }
                time.sleep(0.025)

            # Timed out — clean up unhandled cmd.json so queue doesn't go stale
            self.cmd_file.unlink(missing_ok=True)
            raise BridgeError(
                f"Timed out after {wait_sec:.1f}s waiting for UE4SS bridge response to '{op}'. "
                "Make sure Phantom Blade Zero (PBZ.exe) is running and PBZMcpBridge is loaded in UE4SS.log."
            )
