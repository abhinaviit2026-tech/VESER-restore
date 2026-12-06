import pytest

from app.providers.types import Capability, ChatMessage, ChatRequest
from app.providers.registry import ProviderRegistry
from app.router.router import ModelRouter, StatSnapshot


@pytest.fixture
def registry():
    reg = ProviderRegistry()
    yield reg


def _req(text="hello"):
    return ChatRequest(messages=[ChatMessage("user", text)])


def test_offline_compat_mode_routes_to_gemini(registry):
    r = ModelRouter(registry)
    plan = r.route(_req(), mode="offline", allowed_providers={"gemini"})
    assert not plan.is_empty
    assert plan.chain[0].provider == "gemini"


def test_allowed_providers_filter(registry):
    r = ModelRouter(registry)
    plan = r.route(_req("write code in python"), mode="auto",
                   allowed_providers={"gemini"})
    assert {c.provider for c in plan.chain} == {"gemini"}


def test_removed_local_provider_is_never_routed(registry):
    r = ModelRouter(registry)
    plan = r.route(_req("write code"), mode="auto", allowed_providers=None)
    assert all(c.provider != "ollama" for c in plan.chain)
    assert any(c.provider == "gemini" for c in plan.chain)


def test_open_circuit_excludes_candidate(registry):
    class Stats:
        def snapshot(self, provider, model):
            state = "open" if provider == "gemini" else "closed"
            return StatSnapshot(circuit_state=state)

    r = ModelRouter(registry, stats=Stats())
    plan = r.route(_req(), mode="offline", allowed_providers={"gemini"})
    # Gemini is the only compatibility-mode provider and its circuit is open.
    assert plan.is_empty


def test_chat_capability_required(registry):
    r = ModelRouter(registry)
    plan = r.route(_req(), mode="auto", allowed_providers={"gemini"},
                   required_capability=Capability.chat)
    assert not plan.is_empty
