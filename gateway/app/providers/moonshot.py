from __future__ import annotations

import httpx

from app.core.config import settings
from app.providers.base import ModelSpec
from app.providers.openai_compat import OpenAICompatAdapter


class MoonshotAdapter(OpenAICompatAdapter):
    """Moonshot AI — the Kimi models. OpenAI-compatible API with very long
    context windows, so the router favours it for long-context tasks."""

    name = "kimi"
    base_url = "https://api.moonshot.cn/v1"
    supports_vision = True
    models = (
        ModelSpec("moonshot-v1-128k", 128_000, 0.0017, 0.0017),
        ModelSpec("moonshot-v1-32k", 32_000, 0.0007, 0.0007),
        ModelSpec("moonshot-v1-8k", 8_000, 0.00017, 0.00017),
    )

    def __init__(self, client: httpx.AsyncClient):
        super().__init__(client)
        self.api_key = settings.moonshot_api_key
