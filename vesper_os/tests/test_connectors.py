"""Contract tests: every discovered connector must load and expose valid tools.

These run WITHOUT credentials — they assert structural correctness (unique,
namespaced tool names; schema-valid params; handlers whose signatures match
their declared params; graceful health_check) rather than live API behaviour.
"""

from __future__ import annotations

import inspect

import pytest

from vesper_os.config import SecretStore, Settings
from vesper_os.core.connector import Connector
from vesper_os.core.manager import MCPManager
from vesper_os.core.registry import ToolRegistry


@pytest.fixture(scope="module")
def loaded():
    settings = Settings().load()
    secrets = SecretStore(settings)
    registry = ToolRegistry()
    mgr = MCPManager(registry, settings=settings, secrets=secrets, bridge=None)
    names = mgr.discover()
    loaded_names = []
    for name in names:
        try:
            mgr.load(name)
            loaded_names.append(name)
        except Exception as e:  # noqa: BLE001
            pytest.fail(f"connector {name} failed to load: {e}")
    return mgr, registry, loaded_names


def test_expected_connectors_present(loaded):
    _, _, names = loaded
    expected = {"llm", "filesystem", "terminal", "web", "github", "slack",
                "notion", "google", "meta", "discord", "trello", "linear",
                "gitlab", "docker", "maps", "youtube", "browser"}
    assert expected.issubset(set(names)), f"missing: {expected - set(names)}"


def test_all_tool_names_unique_and_namespaced(loaded):
    _, registry, _ = loaded
    seen = set()
    for spec in registry.all():
        assert "." in spec.name, f"{spec.name} not namespaced"
        assert spec.name not in seen, f"duplicate {spec.name}"
        seen.add(spec.name)
    assert len(registry) >= 30      # the suite is large


def test_handlers_accept_their_params(loaded):
    _, registry, _ = loaded
    for spec in registry.all():
        accepted = Connector.handler_accepts(spec.handler)
        # Every required param must be accepted by the handler (or **kwargs).
        sig = inspect.signature(spec.handler)
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD
                         for p in sig.parameters.values())
        if has_var_kw:
            continue
        for p in spec.params:
            if p.required:
                assert p.name in accepted, f"{spec.name}: handler lacks '{p.name}'"


def test_gemini_declarations_build(loaded):
    _, registry, _ = loaded
    decls = registry.gemini_declarations()
    fns = decls[0]["function_declarations"]
    assert len(fns) == len(registry)
    for fn in fns:
        assert fn["name"] and "parameters" in fn


def test_health_checks_never_raise(loaded):
    mgr, _, names = loaded
    for name in names:
        ok, msg = mgr.loaded[name].health_check()
        assert isinstance(ok, bool) and isinstance(msg, str)
