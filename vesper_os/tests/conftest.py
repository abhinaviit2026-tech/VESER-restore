"""Shared fixtures."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# Ensure the project root (parent of vesper_os/) is importable.
ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vesper_os.core.manager import MCPManager       # noqa: E402
from vesper_os.core.registry import ToolRegistry    # noqa: E402
from vesper_os.tests.mocks import MockConnector, embed_batch  # noqa: E402


@pytest.fixture
def registry():
    return ToolRegistry(embed_fn=embed_batch)


@pytest.fixture
def manager_with_mock(registry):
    mgr = MCPManager(registry)
    conn = MockConnector()
    conn.name = "mock"
    for spec in conn.tools():
        registry.register("mock", spec)
        mgr._tool_owner[spec.name] = "mock"
    mgr._loaded["mock"] = conn
    registry.build_semantic_index()
    return mgr, conn
