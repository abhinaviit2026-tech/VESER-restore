"""SecretStore — per-connector credentials + OAuth token caching.

Convention
----------
Every connector secret is an environment variable named::

    VESPER_<CONNECTOR>_<FIELD>

e.g. ``VESPER_SLACK_BOT_TOKEN``, ``VESPER_GITHUB_TOKEN``,
``VESPER_NOTION_API_KEY``. A connector's manifest lists the ``<FIELD>`` names it
needs in ``env_vars``; :meth:`Connector.require_secret` reads them through here
and raises a clear :class:`AuthError` when one is missing.

OAuth tokens (e.g. the shared Google credential) are cached as JSON under
``vesper_os/runtime/tokens/<connector>.json`` and refreshed by the connector.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .settings import TOKENS_DIR


class SecretStore:
    ENV_PREFIX = "VESPER"

    def __init__(self, settings=None, tokens_dir: Path | None = None):
        self.settings = settings
        self.tokens_dir = Path(tokens_dir) if tokens_dir else TOKENS_DIR
        self.tokens_dir.mkdir(parents=True, exist_ok=True)

    # ── env secrets ───────────────────────────────────────────────────────────
    def env_name(self, connector: str, key: str) -> str:
        conn = connector.upper().replace("-", "_").replace(".", "_")
        return f"{self.ENV_PREFIX}_{conn}_{key.upper()}"

    def get(self, connector: str, key: str, default: str = "") -> str:
        # 1. canonical VESPER_<CONN>_<KEY>
        val = os.environ.get(self.env_name(connector, key))
        if val:
            return val
        # 2. bare key (lets users reuse e.g. GITHUB_TOKEN they already have)
        bare = os.environ.get(key.upper())
        if bare:
            return bare
        # 3. settings overlay (config json), same canonical name
        if self.settings is not None:
            sv = self.settings.get(self.env_name(connector, key))
            if sv:
                return str(sv)
        return default

    def has(self, connector: str, *keys: str) -> bool:
        return all(self.get(connector, k) for k in keys)

    # ── oauth token cache ─────────────────────────────────────────────────────
    def oauth_token_path(self, connector: str) -> Path:
        return self.tokens_dir / f"{connector}.json"

    def load_oauth(self, connector: str) -> dict | None:
        p = self.oauth_token_path(connector)
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None

    def save_oauth(self, connector: str, data: dict) -> None:
        p = self.oauth_token_path(connector)
        p.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def client_secret_path(self, connector: str) -> Path:
        """Where a connector expects its OAuth *client* secrets JSON.

        Convention: ``runtime/tokens/<connector>_client_secret.json`` or an env
        var ``VESPER_<CONN>_CLIENT_SECRET_FILE`` pointing elsewhere.
        """
        env = self.get(connector, "CLIENT_SECRET_FILE")
        if env:
            return Path(env)
        return self.tokens_dir / f"{connector}_client_secret.json"
