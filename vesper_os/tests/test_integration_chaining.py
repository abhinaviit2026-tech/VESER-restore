"""Integration tests for the required tool-chaining workflows.

These prove the planner + executor produce real, fully-resolved chains for the
three success-criteria commands, with NO unresolved ${stepX.field} placeholders
in the final reply. They use the heuristic (LLM-free) planner so they run
deterministically in CI, plus fake connectors that stand in for the real APIs.
"""

from __future__ import annotations

import re

import pytest

from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec
from vesper_os.core.context import ExecutionContext
from vesper_os.core.executor import PlanExecutor
from vesper_os.core.manager import MCPManager
from vesper_os.core.planner import Planner
from vesper_os.core.registry import ToolRegistry
from vesper_os.core.semantic import SemanticLayer
from vesper_os.tests.mocks import embed_batch

REF_LEFTOVER = re.compile(r"\$\{[^}]+\}")


class FakeServices(Connector):
    """Stands in for github/web/youtube/filesystem/llm with no network/disk."""

    name = "github"   # registered under multiple connector names below

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.written = {}

    def tools(self):
        return [
            ToolSpec(name="github.search_repos", description="search github repos",
                     params=[ToolParam("query", "string", "q", required=True),
                             ToolParam("k", "integer", "k")],
                     returns="data.results", examples=["search github"],
                     side_effects=False, handler=self._gh),
            ToolSpec(name="web.search", description="search the web for news",
                     params=[ToolParam("query", "string", "q", required=True),
                             ToolParam("k", "integer", "k")],
                     returns="data.url, data.text", examples=["search the web", "latest news"],
                     side_effects=False, handler=self._web),
            ToolSpec(name="youtube.search", description="search youtube videos",
                     params=[ToolParam("query", "string", "q", required=True),
                             ToolParam("k", "integer", "k")],
                     returns="data.results", examples=["youtube videos", "find videos"],
                     side_effects=False, handler=self._yt),
            ToolSpec(name="llm.summarize", description="summarize text",
                     params=[ToolParam("text", "string", "t", required=True),
                             ToolParam("style", "string", "s")],
                     returns="value=summary", examples=["summarize"],
                     side_effects=False, handler=self._sum),
            ToolSpec(name="filesystem.write", description="write a file",
                     params=[ToolParam("path", "string", "p", required=True),
                             ToolParam("content", "string", "c", required=True)],
                     returns="value=path", examples=["save to file", "write a file"],
                     handler=self._write),
            ToolSpec(name="filesystem.list", description="list files in a directory",
                     params=[ToolParam("path", "string", "p")],
                     returns="data.files", examples=["list files"],
                     side_effects=False, handler=self._list),
        ]

    def _gh(self, query, k=5):
        return ToolResult.success(value="owner/repo",
                                  summary=f"owner/ai-agents (★100) — about {query}",
                                  results=[{"full_name": "owner/ai-agents"}],
                                  url="https://github.com/owner/ai-agents")

    def _web(self, query, k=5):
        return ToolResult.success(value="https://news/ai",
                                  summary="1. AI news headline — https://news/ai",
                                  url="https://news/ai", text="AI news body about " + query)

    def _yt(self, query, k=5):
        return ToolResult.success(value="https://youtu.be/abc",
                                  summary=f"Video about {query} — https://youtu.be/abc",
                                  results=[{"url": "https://youtu.be/abc"}])

    def _sum(self, text, style="brief"):
        return ToolResult.success(value=f"SUMMARY[{text[:30]}]", summary="summarized")

    def _write(self, path, content):
        self.written[path] = content
        return ToolResult.success(value=path, summary=f"wrote {path}", path=path)

    def _list(self, path=""):
        return ToolResult.success(value="a.txt\nb.txt", summary="2 files",
                                  files=["a.txt", "b.txt"])


@pytest.fixture
def system():
    reg = ToolRegistry(embed_fn=embed_batch)
    mgr = MCPManager(reg)
    conn = FakeServices()
    conn.name = "fake"
    for spec in conn.tools():
        reg.register(spec.name.split(".")[0], spec)
        mgr._tool_owner[spec.name] = spec.name.split(".")[0]
    mgr._loaded["fake"] = conn
    reg.build_semantic_index()
    planner = Planner(gemini=_NoLLM(), registry=reg, semantic=SemanticLayer())
    return planner, mgr, conn


class _NoLLM:
    """Forces the heuristic fallback path."""
    def quick_answer(self, *a, **k):
        return None


def _execute(system, utterance):
    planner, mgr, conn = system
    ctx = ExecutionContext()
    plan = planner.plan(utterance, ctx)
    reply = PlanExecutor(mgr).run(plan, ctx)
    return plan, reply, ctx, conn


def test_github_search_to_filesystem_write(system):
    plan, reply, ctx, conn = _execute(
        system, "search github repositories for AI agents and save results to agents.txt on desktop")
    assert plan.tool_names() == ["github.search_repos", "filesystem.write"]
    # The write step received the resolved github summary, not a placeholder.
    written = list(conn.written.values())[0]
    assert "ai-agents" in written
    assert not REF_LEFTOVER.search(written)
    assert not REF_LEFTOVER.search(reply)


def test_web_search_to_summarize(system):
    plan, reply, ctx, conn = _execute(system, "search latest AI news and summarize")
    assert plan.tool_names() == ["web.search", "llm.summarize"]
    assert ctx.vars["step2"].ok
    assert reply.startswith("SUMMARY[")
    assert not REF_LEFTOVER.search(reply)


def test_youtube_search_to_filesystem_write(system):
    plan, reply, ctx, conn = _execute(
        system, "find youtube videos about GPT-5 and save links to links.txt")
    assert plan.tool_names() == ["youtube.search", "filesystem.write"]
    written = list(conn.written.values())[0]
    assert "youtu.be" in written
    assert not REF_LEFTOVER.search(reply)


def test_no_unresolved_placeholders_in_any_workflow(system):
    for cmd in [
        "search github repositories for AI agents and save results to agents.txt on desktop",
        "search latest AI news and summarize",
        "find youtube videos about GPT-5 and save links to links.txt",
        "list files in my desktop",
    ]:
        _, reply, _, _ = _execute(system, cmd)
        assert not REF_LEFTOVER.search(reply), f"placeholder leaked for: {cmd}"
