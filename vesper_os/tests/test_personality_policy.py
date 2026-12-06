from personality_policy import PERSONALITY_POLICY, compose_personality


def test_policy_matches_jarvis_and_keeps_medium_friendliness():
    lower = PERSONALITY_POLICY.lower()
    assert "jarvis" in lower
    assert "medium friendliness" in lower
    assert "composed" in lower and "precise" in lower and "dependable" in lower
    assert "restrained dry wit" in lower
    assert "correct it calmly" in lower


def test_policy_is_appended_once():
    prompt = compose_personality("You are Vesper.")
    assert prompt.count("PERSONALITY POLICY:") == 1
    assert compose_personality(prompt) == prompt
