from __future__ import annotations

import httpx

from app.core.config import settings
from app.providers.base import ModelSpec
from app.providers.openai_compat import OpenAICompatAdapter


class DeepSeekAdapter(OpenAICompatAdapter):
    """DeepSeek — OpenAI-compatible. `deepseek-reasoner` is a strong, cheap
    reasoning/math model the router favours for those tasks."""

    name = "deepseek"
    base_url = "https://api.deepseek.com/v1"
    models = (
        ModelSpec("deepseek-chat", 64_000, 0.00027, 0.0011),
        ModelSpec("deepseek-reasoner", 64_000, 0.00055, 0.00219),
    )

    def __init__(self, client: httpx.AsyncClient):
        super().__init__(client)
        self.api_key = settings.deepseek_api_key
