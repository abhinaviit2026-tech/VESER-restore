from __future__ import annotations

import httpx

from app.core.config import settings
from app.providers.base import ModelSpec
from app.providers.openai_compat import OpenAICompatAdapter


class OpenAIAdapter(OpenAICompatAdapter):
    name = "openai"
    base_url = "https://api.openai.com/v1"
    supports_vision = True
    embedding_model = "text-embedding-3-small"
    models = (
        ModelSpec("gpt-4o", 128_000, 0.0025, 0.01),
        ModelSpec("gpt-4o-mini", 128_000, 0.00015, 0.0006),
        ModelSpec("o3-mini", 200_000, 0.0011, 0.0044),
    )

    def __init__(self, client: httpx.AsyncClient):
        super().__init__(client)
        self.api_key = settings.openai_api_key
