"""Settings — layered configuration for VESPER OS.

Resolution order (later overrides earlier), mirroring the monolith's
``_apply_config_overlay`` pattern so both halves feel consistent:

  1. Built-in defaults (below).
  2. ``vesper_os/config/defaults.json`` if present.
  3. The JSON file pointed to by ``$VESPER_CONFIG`` (or ``vesper_config.json`` in
     the project root) — shared with the monolith.
  4. ``.env`` (via python-dotenv if installed; otherwise a tiny built-in parser)
     and real environment variables.

The ``.env`` loading is also what makes per-connector ``VESPER_*`` secrets
available to :class:`~vesper_os.config.secrets.SecretStore`.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

log = logging.getLogger("vesper_os.settings")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent      # …/VESER
PKG_ROOT = Path(__file__).resolve().parent.parent                 # …/vesper_os
RUNTIME_DIR = PKG_ROOT / "runtime"
TOKENS_DIR = RUNTIME_DIR / "tokens"
LOGS_DIR = RUNTIME_DIR / "logs"

_DEFAULTS: dict[str, Any] = {
    "OWNER_NAME": "Sir",
    "WAKE_GREETING": "Yes, Sir?",
    # Planning / routing knobs.
    "SHORTLIST_K": 14,
    "DRY_RUN": False,
    # Voice loop.
    "VOICE_ENABLED": True,
    "CONFIRM_SIDE_EFFECTS": False,   # if True, speak the plan before running it
    # Connector toggles (a connector can also disable itself via its manifest).
    "DISABLED_CONNECTORS": [],
    # External MCP servers file.
    "EXTERNAL_MCP_FILE": str(PKG_ROOT / "external" / "servers.json"),
    "MOUNT_EXTERNAL_MCP": False,
}


def _load_dotenv(path: Path, *, override: bool = False) -> None:
    """Load a .env file into os.environ.

    ``.vesper-api.env`` is an intentionally local, gitignored override used by
    every launcher. It must win over retired keys in the older project .env.
    """
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv(path, override=override)
        return
    except Exception:  # noqa: BLE001 — dotenv not installed; use minimal parser
        pass
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if override or key not in os.environ:
            os.environ[key] = val


class Settings:
    def __init__(self):
        self._data: dict[str, Any] = dict(_DEFAULTS)
        self._loaded = False

    def load(self) -> "Settings":
        # 2. package defaults.json
        self._overlay_file(PKG_ROOT / "config" / "defaults.json")
        # 3. shared VESPER_CONFIG / vesper_config.json
        cfg = os.environ.get("VESPER_CONFIG") or str(PROJECT_ROOT / "vesper_config.json")
        self._overlay_file(Path(cfg))
        # 4. .env files (project root + package config)
        _load_dotenv(PROJECT_ROOT / ".env")
        _load_dotenv(PKG_ROOT / "config" / ".env")
        _load_dotenv(PROJECT_ROOT / ".vesper-api.env", override=True)
        # Env overrides for known scalar keys (VESPER_OS_<KEY>).
        for key in list(self._data):
            env_key = f"VESPER_OS_{key}"
            if env_key in os.environ:
                self._data[key] = _coerce(os.environ[env_key], self._data[key])
        # Ensure runtime dirs exist.
        TOKENS_DIR.mkdir(parents=True, exist_ok=True)
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        self._loaded = True
        return self

    def _overlay_file(self, path: Path) -> None:
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._data.update(data)
        except Exception as e:  # noqa: BLE001
            log.warning("could not read config %s: %s", path, e)

    # ── dict-ish access ───────────────────────────────────────────────────────
    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def __contains__(self, key: str) -> bool:
        return key in self._data

    def as_dict(self) -> dict:
        return dict(self._data)


def _coerce(raw: str, like: Any) -> Any:
    if isinstance(like, bool):
        return raw.lower() in ("1", "true", "yes", "on")
    if isinstance(like, int):
        try:
            return int(raw)
        except ValueError:
            return like
    if isinstance(like, list):
        return [x.strip() for x in raw.split(",") if x.strip()]
    return raw
