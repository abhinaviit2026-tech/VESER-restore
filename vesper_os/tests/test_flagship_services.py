from pathlib import Path

import pytest

from flagship_services import FlagshipServices


def test_meeting_summary_and_actions(tmp_path: Path):
    suite = FlagshipServices(tmp_path)
    meeting = suite.meetings.start("Standup")
    suite.meetings.append(meeting["id"], "Build is green", "A")
    suite.meetings.append(meeting["id"], "Action: Riya will ship the release tomorrow", "B")
    done = suite.meetings.finish(meeting["id"])
    assert done["status"] == "completed"
    assert done["action_items"] == ["Action: Riya will ship the release tomorrow"]


def test_workflow_suggested_after_three_repeats(tmp_path: Path):
    suite = FlagshipServices(tmp_path)
    actions = [{"action": "command", "payload": {"command": "npm test"}}]
    assert not suite.workflows.observe("Test", actions)["suggested"]
    suite.workflows.observe("Test", actions)
    assert suite.workflows.observe("Test", actions)["suggested"]
    assert len(suite.workflows.state()["skills"]) == 1


def test_pairing_code_is_one_time_and_tokens_not_leaked_in_state(tmp_path: Path):
    suite = FlagshipServices(tmp_path)
    code = suite.continuity.create_code()["code"]
    device = suite.continuity.pair(code, "Pixel")
    assert device["token"]
    assert "token" not in suite.continuity.state()["devices"][0]
    with pytest.raises(ValueError):
        suite.continuity.pair(code, "Other")


def test_proactive_mode_is_opt_in(tmp_path: Path):
    suite = FlagshipServices(tmp_path)
    assert suite.proactive.scan()["enabled"] is False
    assert suite.proactive.configure(True)["enabled"] is True


def test_native_ide_context_wins_over_recent_file_fallback(tmp_path: Path):
    context = tmp_path / "data" / "action_mode" / "ide_context.json"
    context.parent.mkdir(parents=True)
    context.write_text('{"captured_at": 9999999999, "editor": {"relative_path": "app/main.py"}}', encoding="utf-8")
    state = FlagshipServices(tmp_path).ide.snapshot()
    assert state["likely_selected_file"] == "app/main.py"
    assert state["native"]["stale"] is False
