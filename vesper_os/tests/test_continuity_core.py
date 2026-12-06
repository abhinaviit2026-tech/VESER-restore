from continuity_core import ContinuityCore


def test_continuity_persists_recap_and_style(tmp_path):
    first = ContinuityCore(tmp_path)
    first.observe("user", "bhai mera Vesper UI context yaad rakhna", kind="command")
    first.observe("result", "UI context saved successfully", kind="result")
    first.end_session()

    second = ContinuityCore(tmp_path)
    state = second.state(include_telemetry=False)
    assert state["profile"]["turns"] == 1
    assert state["profile"]["preferences"]["language"] == "Hinglish"
    assert any("context saved" in item["text"] for item in state["recap"]["last_session"])


def test_continuity_redacts_secrets_and_can_forget(tmp_path):
    core = ContinuityCore(tmp_path)
    item = core.observe("user", "API_KEY=super-secret-value", kind="memory")
    assert "super-secret-value" not in core.search("API_KEY")[0]["text"]
    assert core.forget(item["id"])
    assert core.search("API_KEY") == []
    pinned = core.pin("Keep replies concise")
    assert core.forget(pinned["id"])
    assert not core.state(include_telemetry=False)["pins"]


def test_awareness_answers_are_honest(tmp_path):
    core = ContinuityCore(tmp_path)
    answer = core.answer_query("mera dimag read karo")
    assert "literally read nahi" in answer
    reflection = core.reflect()
    assert reflection["ideas"]
    assert all("basis" in idea and "confidence" in idea for idea in reflection["ideas"])
