"""End-to-end API tests with a stubbed inference layer (no provider network)."""
import pytest

from app.providers.types import CompletionResult, StreamChunk, TokenUsage
from app.router.router import RouteCandidate
from app.services.inference import ExecOutcome

pytestmark = pytest.mark.asyncio


class StubInference:
    """Deterministic stand-in for InferenceService."""
    def __init__(self, text="Hello from VESPER"):
        self._text = text

    async def complete(self, req, chain):
        cand = chain[0]
        return ExecOutcome(
            result=CompletionResult(
                text=self._text, model=cand.model, provider=cand.provider,
                usage=TokenUsage(prompt_tokens=8, completion_tokens=4)),
            candidate=RouteCandidate(cand.provider, cand.model, 1.0),
            latency_ms=12.5, attempts=1)

    async def stream(self, req, chain):
        cand = chain[0]
        for piece in ["Hello", " from", " VESPER"]:
            yield StreamChunk(delta=piece), RouteCandidate(cand.provider, cand.model, 1.0)
        yield StreamChunk(done=True, usage=TokenUsage(8, 3)), \
            RouteCandidate(cand.provider, cand.model, 1.0)


async def _bootstrap(client):
    """Register a user, get JWT, mint an API key. Returns the vsp_ key."""
    r = await client.post("/v1/auth/register",
                          json={"email": "t@vesper.ai", "password": "password123"})
    assert r.status_code == 201, r.text
    jwt = r.json()["access_token"]
    r = await client.post("/v1/keys", headers={"Authorization": f"Bearer {jwt}"},
                          json={"name": "test"})
    assert r.status_code == 201, r.text
    return r.json()["api_key"]


async def test_health_is_public(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


async def test_auth_required_for_chat(client):
    r = await client.post("/v1/chat/completions",
                          json={"messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 401


async def test_api_key_lifecycle_and_chat(client):
    key = await _bootstrap(client)
    assert key.startswith("vsp_")
    client.app.state.inference = StubInference()

    r = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"messages": [{"role": "user", "content": "Say hi"}], "mode": "auto"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["content"] == "Hello from VESPER"
    assert body["routing"]["provider"] == "gemini"
    assert body["usage"]["total_tokens"] == 12

    # Usage was recorded.
    r = await client.get("/v1/usage", headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 200
    assert r.json()["totals_30d"]["requests"] == 1


async def test_streaming(client):
    key = await _bootstrap(client)
    client.app.state.inference = StubInference()
    r = await client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"messages": [{"role": "user", "content": "Say hi"}], "stream": True})
    assert r.status_code == 200
    assert "event: routing" in r.text
    assert "Hello" in r.text
    assert "[DONE]" in r.text


async def test_revoked_key_rejected(client):
    key = await _bootstrap(client)
    # list keys via JWT to get id, then revoke
    r = await client.post("/v1/auth/login",
                          json={"email": "t@vesper.ai", "password": "password123"})
    jwt = r.json()["access_token"]
    keys = (await client.get("/v1/keys",
                             headers={"Authorization": f"Bearer {jwt}"})).json()
    kid = keys[0]["id"]
    await client.delete(f"/v1/keys/{kid}", headers={"Authorization": f"Bearer {jwt}"})

    r = await client.get("/v1/me", headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 401
