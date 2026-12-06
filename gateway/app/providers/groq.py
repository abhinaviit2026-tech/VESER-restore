from __future__ import annotations

import httpx

from app.core.config import settings
from app.providers.base import ModelSpec
from app.providers.openai_compat import OpenAICompatAdapter


class GroqAdapter(OpenAICompatAdapter):
    """Groq — OpenAI-compatible, extremely low latency (LPU inference). Preferred
    by the router for fast/voice tasks."""

    name = "groq"
    base_url = "https://api.groq.com/openai/v1"
    models = (
        ModelSpec("llama-3.3-70b-versatile", 128_000, 0.00059, 0.00079),
        ModelSpec("llama-3.1-8b-instant", 128_000, 0.00005, 0.00008),
    )

    def __init__(self, client: httpx.AsyncClient):
        super().__init__(client)
        self.api_key = settings.groq_api_key
