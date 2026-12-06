from __future__ import annotations

import httpx

from app.core.config import settings
from app.providers.base import ModelSpec
from app.providers.openai_compat import OpenAICompatAdapter


class ZhipuAdapter(OpenAICompatAdapter):
    """Zhipu AI — the GLM models. Exposes an OpenAI-compatible endpoint."""

    name = "glm"
    base_url = "https://open.bigmodel.cn/api/paas/v4"
    supports_vision = True
    embedding_model = "embedding-3"
    models = (
        ModelSpec("glm-4-plus", 128_000, 0.0007, 0.0007),
        ModelSpec("glm-4-flash", 128_000, 0.0, 0.0),
        ModelSpec("glm-4v-plus", 8_000, 0.0007, 0.0007),
    )

    def __init__(self, client: httpx.AsyncClient):
        super().__init__(client)
        self.api_key = settings.zhipu_api_key
