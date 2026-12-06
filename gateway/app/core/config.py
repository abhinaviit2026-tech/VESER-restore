"""
Central configuration — the single source of truth for runtime settings.

Everything is read from the environment (12-factor); nothing is hardcoded. A
`.env` file is loaded for local development. Provider API keys live here too, so
the rest of the app never reads `os.environ` directly — it asks `settings`.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from secrets import token_urlsafe
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo-relative paths used for default config file locations.
PACKAGE_DIR = Path(__file__).resolve().parent.parent          # …/gateway/app
GATEWAY_DIR = PACKAGE_DIR.parent                               # …/gateway
PROJECT_ROOT = GATEWAY_DIR.parent                              # …/VESER (parent repo)

# Two-layer env loading: the project-root `.env` (shared with vesper.py — holds
# provider keys) is the base; the gateway's own `.env` is loaded last and wins.
# A key set in EITHER file is picked up. pydantic-settings ignores files that
# don't exist, so this is safe if the root `.env` is absent. (OS environment
# variables still override both, per 12-factor.)
_ENV_FILES = (str(PROJECT_ROOT / ".env"), str(GATEWAY_DIR / ".env"))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILES,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── App ───────────────────────────────────────────────────────────────────
    app_name: str = "VESPER AI Gateway"
    environment: str = Field(default="development")  # development | production
    debug: bool = Field(default=True)
    host: str = "0.0.0.0"
    port: int = 8080

    # ── Security / auth ─────────────────────────────────────────────────────────
    # MUST be overridden in production via env. Used to sign JWTs.
    secret_key: str = Field(default_factory=lambda: token_urlsafe(32))
    # Server-side pepper mixed into API-key hashes (defense-in-depth vs DB theft).
    api_key_pepper: str = Field(default_factory=lambda: token_urlsafe(32))
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 60 * 12
    api_key_prefix: str = "vsp_"

    # ── Database ────────────────────────────────────────────────────────────────
    # SQLite (aiosqlite) by default so it runs with zero infra; set a
    # postgresql+asyncpg:// URL in production.
    database_url: str = Field(
        default=f"sqlite+aiosqlite:///{(GATEWAY_DIR / 'vesper_gateway.db').as_posix()}"
    )
    db_echo: bool = False

    # ── Redis (optional) ────────────────────────────────────────────────────────
    # When unset, rate-limiting and caching transparently fall back to in-memory.
    redis_url: Optional[str] = None

    # ── CORS ────────────────────────────────────────────────────────────────────
    cors_origins: str = "*"  # comma-separated list, or "*"

    # ── Routing ─────────────────────────────────────────────────────────────────
    routing_config_path: str = str(PACKAGE_DIR / "router" / "config.yaml")
    plans_config_path: str = str(PACKAGE_DIR / "config" / "plans.yaml")
    default_mode: str = "auto"

    # ── Resilience ──────────────────────────────────────────────────────────────
    request_timeout_s: float = 60.0
    max_fallback_attempts: int = 4
    retries_per_provider: int = 1
    circuit_fail_threshold: int = 5      # consecutive failures → open
    circuit_reset_after_s: float = 30.0  # open → half-open cooldown

    # ── Cache ───────────────────────────────────────────────────────────────────
    cache_enabled: bool = True
    cache_ttl_s: int = 3600

    # ── Provider credentials & endpoints ────────────────────────────────────────
    gemini_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None
    anthropic_api_key: Optional[str] = None
    groq_api_key: Optional[str] = None
    deepseek_api_key: Optional[str] = None
    moonshot_api_key: Optional[str] = None   # Kimi
    zhipu_api_key: Optional[str] = None      # GLM

    @property
    def cors_origin_list(self) -> list[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    """Cached singleton — import this everywhere instead of constructing Settings."""
    return Settings()


settings = get_settings()
