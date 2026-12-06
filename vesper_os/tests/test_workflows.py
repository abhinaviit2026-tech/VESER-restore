from __future__ import annotations

from pathlib import Path

from vesper_os.core.permissions import PermissionCenter
from vesper_os.workflows.models import WorkflowPlan, WorkflowStep
from vesper_os.workflows.recorder import WorkflowRecorder
from vesper_os.workflows.replay import WorkflowReplayer
from vesper_os.workflows.workflow_skill import WorkflowSkill
from vesper_os.workflows.workflow_store import WorkflowStore, slugify


def test_recorder_captures_steps_and_stops():
    rec = WorkflowRecorder()
    assert not rec.is_recording
    rec.start("daily report")
    assert rec.is_recording
    rec.record_step("open_app", {"name": "notepad"})
    rec.record_step("type_text", {"text": "hello"})
    plan = rec.stop()
    assert not rec.is_recording
    assert plan is not None
    assert plan.name == "daily report"
    assert len(plan.steps) == 2


def test_recorder_ignores_steps_when_not_recording():
    rec = WorkflowRecorder()
    rec.record_step("open_app", {"name": "notepad"})
    assert rec.stop() is None


def test_workflow_store_round_trip(tmp_path: Path):
    store = WorkflowStore(tmp_path)
    plan = WorkflowPlan(name="Daily Report", steps=[WorkflowStep(kind="open_url", params={"url": "https://example.com"})])
    store.save(plan)
    loaded = store.load("Daily Report")
    assert loaded is not None
    assert loaded.steps[0].kind == "open_url"
    assert store.exists("daily_report")
    assert slugify("Daily Report!") == "daily_report"
    assert store.delete("Daily Report")
    assert store.load("Daily Report") is None


def test_replay_dry_run_never_executes(tmp_path: Path):
    permissions = PermissionCenter(tmp_path / "permissions.json")
    replayer = WorkflowReplayer(permissions)
    plan = WorkflowPlan(name="test", steps=[WorkflowStep(kind="run_command", params={"command": "echo hi"})])
    summary = replayer.dry_run(plan)
    assert summary.dry_run is True
    assert summary.results[0].status == "dry_run"
    assert plan.last_run_status == "dry_run"


def test_replay_runs_open_url_step(tmp_path: Path, monkeypatch):
    permissions = PermissionCenter(tmp_path / "permissions.json")
    opened = {}

    def fake_open(url):
        opened["url"] = url
        return True

    monkeypatch.setattr("vesper_os.workflows.replay.webbrowser.open", fake_open)
    replayer = WorkflowReplayer(permissions)
    plan = WorkflowPlan(name="test", steps=[WorkflowStep(kind="open_url", params={"url": "https://example.com"})])
    summary = replayer.run(plan)
    assert summary.results[0].status == "ok"
    assert opened["url"] == "https://example.com"
    assert plan.last_run_status == "ok"


def test_replay_risky_step_denied_by_default_permission(tmp_path: Path):
    permissions = PermissionCenter(tmp_path / "permissions.json")
    replayer = WorkflowReplayer(permissions)
    plan = WorkflowPlan(name="test", steps=[WorkflowStep(kind="run_command", params={"command": "echo hi"})])
    summary = replayer.run(plan)
    assert summary.results[0].status in ("dry_run", "skipped")


def test_replay_substitutes_variables(tmp_path: Path, monkeypatch):
    permissions = PermissionCenter(tmp_path / "permissions.json")
    opened = {}
    monkeypatch.setattr("vesper_os.workflows.replay.webbrowser.open", lambda url: opened.setdefault("url", url))
    replayer = WorkflowReplayer(permissions)
    plan = WorkflowPlan(name="test", steps=[WorkflowStep(kind="open_url", params={"url": "https://{host}/x"})],
                          variables={"host": "example.com"})
    replayer.run(plan)
    assert opened["url"] == "https://example.com/x"


def test_workflow_skill_record_save_list_run(tmp_path: Path, monkeypatch):
    permissions = PermissionCenter(tmp_path / "permissions.json")
    monkeypatch.setattr("vesper_os.workflows.replay.webbrowser.open", lambda url: None)
    skill = WorkflowSkill(tmp_path, permissions)

    assert "Recording started" in skill.handle("start recording workflow")
    skill.recorder.record_step("open_url", {"url": "https://example.com"})
    stop_msg = skill.handle("stop recording workflow")
    assert "1 step" in stop_msg

    save_msg = skill.handle("save this workflow as my report")
    assert "Saved workflow 'my report'" in save_msg

    listing = skill.handle("show my workflows")
    assert "my report" in listing

    run_msg = skill.handle("run workflow my report")
    assert "my report" in run_msg

    delete_msg = skill.handle("delete workflow my report")
    assert "Deleted workflow" in delete_msg
