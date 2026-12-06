from __future__ import annotations

import pytest

from vesper_os.core.semantic import SemanticLayer


@pytest.fixture
def sem():
    return SemanticLayer()


@pytest.mark.parametrize("phrase", [
    "remind me tomorrow",
    "don't let me forget",
    "ping me later about it",
    "set a reminder",
    "nudge me at 5",
])
def test_reminder_family_converges(sem, phrase):
    assert sem.intent_hint(phrase) == "reminder"


def test_hindi_verbs_normalized(sem):
    assert "open" in sem.normalize("chrome kholo")
    assert "send" in sem.normalize("message bhejo")
    assert "search" in sem.normalize("AI news dhundo")


def test_synonym_expansion(sem):
    assert "give me" in sem.normalize("gimme the news")


def test_annotate_bundle(sem):
    ann = sem.annotate("don't let me forget to call mom")
    assert ann["intent_hint"] == "reminder"
    assert isinstance(ann["normalized"], str)
