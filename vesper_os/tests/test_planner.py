from __future__ import annotations

import json

from vesper_os.core.context import ExecutionContext
from vesper_os.core.planner import Planner
from vesper_os.core.registry import ToolRegistry
from vesper_os.core.semantic import SemanticLayer
from vesper_os.tests.mocks import MockConnector, MockLLM, embed_batch


def _planner(llm):
    reg = ToolRegistry(embed_fn=embed_batch)
    conn = MockConnector()
    conn.name = "mock"
    for s in conn.tools():
        reg.register("mock", s)
    # Add an llm.answer so the fallback path has something to route to.
    from vesper_os.core.connector import ToolParam, ToolResult, ToolSpec
    reg.register("llm", ToolSpec(name="llm.answer", description="answer anything",
                                 params=[ToolParam("text", "string", "t", required=True)],
                                 examples=["answer a question"],
                                 handler=lambda **k: ToolResult.success(value="42")))
    reg.register("desktop", ToolSpec(
        name="desktop.open", description="open app website URL file or folder",
        params=[
            ToolParam("target", "string", "target", required=True),
            ToolParam("preferred_kind", "string", "kind", enum=["auto", "app", "website"]),
        ],
        examples=["open chrome", "youtube kholo", "open downloads folder"],
        handler=lambda **k: ToolResult.success(value="opened"),
    ))
    reg.build_semantic_index()
    sem = SemanticLayer(llm, reg)
    return Planner(llm, reg, sem), reg


def test_planner_parses_multistep_json():
    plan_json = json.dumps({
        "steps": [
            {"id": "step1", "tool": "mock.produce_url", "args": {"name": "doc"}},
            {"id": "step2", "tool": "mock.consume",
             "args": {"url": "${step1.url}"}, "depends_on": ["step1"]},
        ],
        "speak_template": "Done, Sir.",
    })
    planner, _ = _planner(MockLLM(plan_json))
    plan = planner.plan("make a url and consume it", ExecutionContext())
    assert len(plan.steps) == 2
    assert plan.steps[1].tool == "mock.consume"
    assert plan.source == "planner"


def test_planner_validates_unknown_tool_then_falls_back():
    bad = json.dumps({"steps": [{"id": "s", "tool": "does.not_exist", "args": {}}],
                      "speak_template": "x"})
    # LLM returns the same bad plan on retry too → planner falls back to llm.answer.
    planner, _ = _planner(MockLLM(bad))
    plan = planner.plan("do something impossible", ExecutionContext())
    assert plan.source == "fallback"
    assert plan.steps and plan.steps[0].tool == "llm.answer"


def test_planner_fallback_when_llm_unavailable():
    planner, _ = _planner(MockLLM(""))      # empty → no plan
    plan = planner.plan("whatever", ExecutionContext())
    assert plan.source == "fallback"
    assert plan.steps[0].tool == "llm.answer"


def test_planner_fallback_opens_app_without_llm():
    planner, _ = _planner(MockLLM(""))
    plan = planner.plan("Chrome kholo", ExecutionContext())
    assert plan.source == "fallback"
    assert plan.steps[0].tool == "desktop.open"
    assert plan.steps[0].args == {"target": "Chrome", "preferred_kind": "auto"}


def test_planner_open_downloads_is_not_misrouted_to_file_listing():
    planner, _ = _planner(MockLLM(""))
    plan = planner.plan("open downloads folder", ExecutionContext())
    assert plan.steps[0].tool == "desktop.open"
    assert plan.steps[0].args["target"] == "downloads folder"


def test_planner_creates_a_folder_without_an_llm():
    planner, reg = _planner(MockLLM(""))
    from vesper_os.core.connector import ToolParam, ToolResult, ToolSpec
    reg.register("filesystem", ToolSpec(
        name="filesystem.create_directory", description="create a local folder",
        params=[ToolParam("path", "string", "folder", required=True)],
        handler=lambda **k: ToolResult.success(value=k["path"]),
    ))
    plan = planner.plan("create Project Notes folder on desktop", ExecutionContext())
    assert plan.steps[0].tool == "filesystem.create_directory"
    assert plan.steps[0].args["path"].endswith("Desktop\\Project Notes")


def test_planner_delegates_an_explicit_communication_task():
    planner, reg = _planner(MockLLM(""))
    from vesper_os.core.connector import ToolParam, ToolResult, ToolSpec
    reg.register("communications", ToolSpec(
        name="communications.create_task", description="create background communication task",
        params=[ToolParam("platform", "string", "platform", required=True),
                ToolParam("recipient", "string", "recipient", required=True),
                ToolParam("objective", "string", "objective", required=True),
                ToolParam("mode", "string", "mode"), ToolParam("authorized", "boolean", "approved")],
        handler=lambda **k: ToolResult.success(value=k),
    ))
    plan = planner.plan("WhatsApp par Rahul se project requirements collect karo", ExecutionContext())
    assert plan.steps[0].tool == "communications.create_task"
    assert plan.steps[0].args["recipient"] == "Rahul"
    assert plan.steps[0].args["authorized"] is True


def test_planner_handles_gemini_double_underscore_names():
    plan_json = json.dumps({
        "steps": [{"id": "s", "tool": "mock__echo", "args": {"text": "hi"}}],
        "speak_template": "${s.value}",
    })
    planner, _ = _planner(MockLLM(plan_json))
    plan = planner.plan("echo hi", ExecutionContext())
    assert plan.steps[0].tool == "mock.echo"     # repaired to dotted form


def test_clarify_passthrough():
    plan_json = json.dumps({"steps": [], "speak_template": "",
                            "clarify": "Which channel, Sir?"})
    planner, _ = _planner(MockLLM(plan_json))
    plan = planner.plan("post to slack", ExecutionContext())
    assert plan.clarify == "Which channel, Sir?"
