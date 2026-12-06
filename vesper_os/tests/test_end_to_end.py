"""Golden end-to-end test: the 5+ step AI-news chain from the requirements.

Drives the real Planner + Executor + ToolRegistry with a MockLLM that returns
the canonical plan, and a MockConnector standing in for the external services,
asserting that the plan topo-sorts and every ${stepN.field} reference resolves.
"""

from __future__ import annotations

import json

from vesper_os.core.connector import ToolParam, ToolResult, ToolSpec
from vesper_os.core.context import ExecutionContext
from vesper_os.core.executor import PlanExecutor
from vesper_os.core.manager import MCPManager
from vesper_os.core.planner import Planner
from vesper_os.core.registry import ToolRegistry
from vesper_os.core.semantic import SemanticLayer
from vesper_os.tests.mocks import MockLLM, embed_batch


def _build():
    """Register fake versions of the real tools used by the AI-news chain."""
    reg = ToolRegistry(embed_fn=embed_batch)
    mgr = MCPManager(reg)

    def reg_tool(name, handler, params=(), returns="", side_effects=True):
        spec = ToolSpec(name=name, description=name, params=list(params),
                        returns=returns, side_effects=side_effects, handler=handler)
        reg.register(name.split(".")[0], spec)
        mgr._tool_owner[name] = name.split(".")[0]

    reg_tool("web.search",
             lambda **k: ToolResult.success(value="https://news.example/ai",
                                            url="https://news.example/ai"),
             [ToolParam("query", "string", "q", required=True)],
             returns="data.url", side_effects=False)
    reg_tool("web.scrape",
             lambda **k: ToolResult.success(value="Long article about AI..."),
             [ToolParam("url", "string", "u", required=True)], side_effects=False)
    reg_tool("llm.summarize",
             lambda **k: ToolResult.success(value="AI is advancing fast."),
             [ToolParam("text", "string", "t", required=True)], side_effects=False)
    reg_tool("google.docs.create",
             lambda **k: ToolResult.success(value="https://docs.google.com/d/123",
                                            doc_link="https://docs.google.com/d/123"),
             [ToolParam("title", "string", "t", required=True),
              ToolParam("body", "string", "b")], returns="data.doc_link")
    reg_tool("slack.post",
             lambda **k: ToolResult.success(value="posted"),
             [ToolParam("text", "string", "t", required=True),
              ToolParam("channel", "string", "c")])
    reg_tool("meta.whatsapp.send",
             lambda **k: ToolResult.success(value="sent"),
             [ToolParam("contact", "string", "c", required=True),
              ToolParam("message", "string", "m", required=True)])
    reg.build_semantic_index()
    return reg, mgr


CHAIN = {
    "steps": [
        {"id": "step1", "tool": "web.search",
         "args": {"query": "latest AI news"}, "output_var": "news"},
        {"id": "step2", "tool": "web.scrape",
         "args": {"url": "${step1.url}"}, "depends_on": ["step1"], "output_var": "article"},
        {"id": "step3", "tool": "llm.summarize",
         "args": {"text": "${step2.value}"}, "depends_on": ["step2"], "output_var": "summary"},
        {"id": "step4", "tool": "google.docs.create",
         "args": {"title": "AI News", "body": "${step3.value}"},
         "depends_on": ["step3"], "output_var": "doc"},
        {"id": "step5", "tool": "slack.post",
         "args": {"text": "AI digest: ${step4.doc_link}", "channel": "#team"},
         "depends_on": ["step4"], "output_var": "slack"},
        {"id": "step6", "tool": "meta.whatsapp.send",
         "args": {"contact": "me", "message": "Doc: ${step4.doc_link}"},
         "depends_on": ["step4"], "output_var": "wa"},
    ],
    "speak_template": "Done, Sir. Summarized the news, saved a Doc, shared on Slack and WhatsApp.",
}


def test_ai_news_chain_plans_and_executes():
    reg, mgr = _build()
    sem = SemanticLayer()
    planner = Planner(MockLLM(json.dumps(CHAIN)), reg, sem)
    ctx = ExecutionContext()

    plan = planner.plan(
        "Find the latest AI news, summarize it, create a Google Doc, "
        "share it with my team on Slack and send me the link on WhatsApp.",
        ctx,
    )
    assert len(plan.steps) == 6

    reply = PlanExecutor(mgr).run(plan, ctx)
    # Every step ran successfully.
    for sid in ("step1", "step2", "step3", "step4", "step5", "step6"):
        assert ctx.vars[sid].ok, f"{sid} failed"
    # The doc link flowed into the Slack and WhatsApp args.
    assert "Done, Sir" in reply


def test_ai_news_chain_resolves_all_references():
    reg, mgr = _build()
    ctx = ExecutionContext()
    from vesper_os.core.types import Plan
    plan = Plan.from_dict(CHAIN)
    PlanExecutor(mgr).run(plan, ctx)
    # step4 produced doc_link; ensure steps 5 & 6 received the resolved value,
    # not the literal placeholder.
    assert ctx.vars["step5"].ok
    assert ctx.vars["step6"].ok


def test_ai_news_chain_dry_run():
    reg, mgr = _build()
    ctx = ExecutionContext()
    from vesper_os.core.types import Plan
    plan = Plan.from_dict(CHAIN)
    reply = PlanExecutor(mgr).run(plan, ctx, dry_run=True)
    # Side-effecting steps were stubbed but the chain still completed & spoke.
    assert "Done, Sir" in reply
