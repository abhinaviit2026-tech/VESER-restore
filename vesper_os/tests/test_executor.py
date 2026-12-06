from __future__ import annotations

from vesper_os.core.context import ExecutionContext
from vesper_os.core.executor import PlanExecutor
from vesper_os.core.types import Plan


def _run(manager, plan_dict, dry_run=False):
    plan = Plan.from_dict(plan_dict)
    ctx = ExecutionContext()
    return PlanExecutor(manager).run(plan, ctx, dry_run=dry_run), ctx


def test_single_step(manager_with_mock):
    mgr, _ = manager_with_mock
    reply, ctx = _run(mgr, {
        "steps": [{"id": "step1", "tool": "mock.echo", "args": {"text": "hi"}}],
        "speak_template": "${step1.value}",
    })
    assert reply == "hi"


def test_plain_speak_template_appends_tool_value(manager_with_mock):
    mgr, _ = manager_with_mock
    reply, ctx = _run(mgr, {
        "steps": [{"id": "step1", "tool": "mock.echo", "args": {"text": "file1\nfile2"}}],
        "speak_template": "Certainly, Sir. Here are the results.",
    })
    assert "Certainly, Sir. Here are the results." in reply
    assert "file1\nfile2" in reply
    assert ctx.vars["step1"].value == "file1\nfile2"


def test_chaining_with_reference(manager_with_mock):
    mgr, _ = manager_with_mock
    reply, ctx = _run(mgr, {
        "steps": [
            {"id": "step1", "tool": "mock.produce_url", "args": {"name": "doc"}},
            {"id": "step2", "tool": "mock.consume",
             "args": {"url": "${step1.url}", "note": "from step1"},
             "depends_on": ["step1"]},
        ],
        "speak_template": "done: ${step2.value}",
    })
    assert "https://example.com/doc" in reply
    assert ctx.vars["step2"].ok


def test_reference_inside_larger_string(manager_with_mock):
    mgr, _ = manager_with_mock
    reply, _ = _run(mgr, {
        "steps": [
            {"id": "a", "tool": "mock.produce_url", "args": {"name": "x"}},
            {"id": "b", "tool": "mock.echo",
             "args": {"text": "link is ${a.url} ok"}, "depends_on": ["a"]},
        ],
        "speak_template": "${b.value}",
    })
    assert reply == "link is https://example.com/x ok"


def test_retry_policy_recovers(manager_with_mock):
    mgr, conn = manager_with_mock
    conn.fail_count = 0
    reply, ctx = _run(mgr, {
        "steps": [{"id": "s", "tool": "mock.flaky", "args": {}, "on_error": "retry"}],
        "speak_template": "${s.value}",
    })
    assert reply == "ok"          # failed twice, third attempt succeeds


def test_abort_stops_downstream(manager_with_mock):
    mgr, _ = manager_with_mock
    reply, ctx = _run(mgr, {
        "steps": [
            {"id": "s1", "tool": "mock.fail", "args": {}, "on_error": "abort"},
            {"id": "s2", "tool": "mock.echo", "args": {"text": "should not run"},
             "depends_on": ["s1"]},
        ],
        "speak_template": "${s2.value}",
    })
    assert "s2" not in ctx.vars or not ctx.vars["s2"].ok
    assert "didn't complete" in reply or "couldn't" in reply.lower()


def test_dry_run_skips_side_effects(manager_with_mock):
    mgr, _ = manager_with_mock
    reply, ctx = _run(mgr, {
        "steps": [{"id": "s", "tool": "mock.side_effect", "args": {"x": "boom"}}],
        "speak_template": "${s.value}",
    }, dry_run=True)
    # The stub value, not the real handler's "did boom".
    assert "dry-run" in ctx.vars["s"].value


def test_dry_run_runs_readonly_for_real(manager_with_mock):
    mgr, _ = manager_with_mock
    reply, ctx = _run(mgr, {
        "steps": [{"id": "s", "tool": "mock.echo", "args": {"text": "real"}}],
        "speak_template": "${s.value}",
    }, dry_run=True)
    assert reply == "real"        # side_effects=False ⇒ executed for real


def test_topological_ordering(manager_with_mock):
    mgr, _ = manager_with_mock
    # step2 authored before its dependency step1; executor must reorder.
    reply, ctx = _run(mgr, {
        "steps": [
            {"id": "step2", "tool": "mock.consume",
             "args": {"url": "${step1.url}"}, "depends_on": ["step1"]},
            {"id": "step1", "tool": "mock.produce_url", "args": {"name": "z"}},
        ],
        "speak_template": "${step2.value}",
    })
    assert "https://example.com/z" in reply
