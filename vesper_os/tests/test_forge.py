from __future__ import annotations

from pathlib import Path

from vesper_os.forge.errors import build_error_lesson, classify_error
from vesper_os.forge.models import CodingRecord
from vesper_os.forge.gemini_fixer import GeminiFixer, extract_code_block
from vesper_os.forge.practice import PracticeMode
from vesper_os.forge.repair import SelfRepairLoop
from vesper_os.forge.retrieval import LessonRetriever
from vesper_os.forge.session import CodingSessionTracker
from vesper_os.forge.storage import LearningStore


def _record(**overrides) -> CodingRecord:
    base = dict(
        task_id="t1",
        timestamp="2026-01-01T00:00:00",
        user_request="fix the flaky import",
        tags=["python", "import"],
        errors_seen=["ModuleNotFoundError: No module named 'requests'"],
        lesson_learned="Install requests into the active venv.",
        final_status="success",
        confidence_score=0.8,
    )
    base.update(overrides)
    return CodingRecord(**base)


# ── storage ──────────────────────────────────────────────────────────────────

def test_storage_save_and_get(tmp_path: Path):
    store = LearningStore(tmp_path / "learning.db")
    record = _record()
    store.save(record)
    loaded = store.get("t1")
    assert loaded is not None
    assert loaded.user_request == "fix the flaky import"
    assert loaded.tags == ["python", "import"]
    assert loaded.errors_seen == ["ModuleNotFoundError: No module named 'requests'"]


def test_storage_upsert_overwrites(tmp_path: Path):
    store = LearningStore(tmp_path / "learning.db")
    store.save(_record(final_status="failed"))
    store.save(_record(final_status="success"))
    assert len(store.all_records()) == 1
    assert store.get("t1").final_status == "success"


def test_storage_stats(tmp_path: Path):
    store = LearningStore(tmp_path / "learning.db")
    store.save(_record(task_id="a", final_status="success", confidence_score=1.0))
    store.save(_record(task_id="b", final_status="failed", confidence_score=0.0))
    stats = store.stats()
    assert stats["total_records"] == 2
    assert stats["by_status"] == {"success": 1, "failed": 1}
    assert stats["average_confidence"] == 0.5


def test_storage_export_import_jsonl(tmp_path: Path):
    store = LearningStore(tmp_path / "learning.db")
    store.save(_record())
    export_path = store.export_jsonl(tmp_path / "backup.jsonl")
    assert export_path.exists()

    store2 = LearningStore(tmp_path / "other" / "learning.db")
    count = store2.import_jsonl(export_path)
    assert count == 1
    assert store2.get("t1").user_request == "fix the flaky import"


# ── retrieval ────────────────────────────────────────────────────────────────

def test_retrieval_keyword_search(tmp_path: Path):
    store = LearningStore(tmp_path / "learning.db")
    store.save(_record(task_id="a", user_request="fix ModuleNotFoundError for requests"))
    store.save(_record(task_id="b", user_request="write a FastAPI health endpoint", errors_seen=[], tags=["fastapi"]))
    retriever = LessonRetriever(store)

    results = retriever.get_relevant_lessons("ModuleNotFoundError requests")
    assert results
    assert results[0].task_id == "a"


def test_retrieval_tag_filter(tmp_path: Path):
    store = LearningStore(tmp_path / "learning.db")
    store.save(_record(task_id="a", tags=["python"]))
    store.save(_record(task_id="b", tags=["fastapi"], user_request="fastapi thing"))
    retriever = LessonRetriever(store)

    results = retriever.get_relevant_lessons("thing", tags=["fastapi"])
    assert all("fastapi" in r.tags for r in results)


def test_retrieval_search_by_error(tmp_path: Path):
    store = LearningStore(tmp_path / "learning.db")
    store.save(_record(task_id="a", errors_seen=["ModuleNotFoundError: No module named 'requests'"]))
    store.save(_record(task_id="b", errors_seen=["SyntaxError: invalid syntax"]))
    retriever = LessonRetriever(store)

    results = retriever.search_by_error("ModuleNotFoundError requests")
    assert results and results[0].task_id == "a"


def test_retrieval_search_by_path(tmp_path: Path):
    store = LearningStore(tmp_path / "learning.db")
    store.save(_record(task_id="a", files_changed=["vesper_os/forge/session.py"]))
    store.save(_record(task_id="b", files_changed=["vesper_os/forge/repair.py"]))
    retriever = LessonRetriever(store)

    results = retriever.search_by_path("session.py")
    assert [r.task_id for r in results] == ["a"]


def test_retrieval_empty_store_returns_empty(tmp_path: Path):
    store = LearningStore(tmp_path / "learning.db")
    retriever = LessonRetriever(store)
    assert retriever.get_relevant_lessons("anything") == []


# ── error learning ───────────────────────────────────────────────────────────

def test_classify_module_not_found():
    sig, cause = classify_error("ModuleNotFoundError: No module named 'requests'")
    assert sig == "module_not_found"
    assert "requests" in cause


def test_classify_unrecognized_error():
    sig, cause = classify_error("Some totally novel failure nobody has seen")
    assert sig == "unclassified"
    assert "novel failure" in cause


def test_build_error_lesson():
    lesson = build_error_lesson(
        "ModuleNotFoundError: No module named 'requests'",
        file_involved="app.py",
        fix_attempted="pip install requests",
        fix_worked=True,
        final_solution="Installed requests in venv.",
    )
    assert lesson.error_signature == "module_not_found"
    assert lesson.fix_worked is True


# ── Gemini fixer helpers ─────────────────────────────────────────────────────

def test_extract_code_block():
    reply = "Here is the fix:\n```python\nprint('hello')\n```\nDone."
    code = extract_code_block(reply)
    assert code == "print('hello')"


def test_extract_code_block_no_fence_returns_none():
    assert extract_code_block("no code here") is None


def test_gemini_is_unavailable_without_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("VESPER_GEMINI_API_KEY", raising=False)
    fixer = GeminiFixer()
    assert fixer.is_available() is False


def test_gemini_suggest_fix_uses_injected_generator():
    fixer = GeminiFixer(generate_fn=lambda prompt: "```python\nprint('fixed')\n```")
    assert "print('fixed')" in (fixer.suggest_fix("task", "error") or "")


# ── session tracker ──────────────────────────────────────────────────────────

def test_session_tracker_run_command_success(tmp_path: Path):
    store = LearningStore(tmp_path / "learning.db")
    tracker = CodingSessionTracker(store)
    session = tracker.start("say hello")
    ok, output = tracker.run_command(session, "echo hello")
    assert ok is True
    assert "hello" in output
    record = tracker.end(session, final_status="success", lesson_learned="works")
    assert store.get(record.task_id).final_status == "success"


def test_session_tracker_run_command_failure_records_error(tmp_path: Path):
    store = LearningStore(tmp_path / "learning.db")
    tracker = CodingSessionTracker(store)
    session = tracker.start("run missing module")
    ok, _ = tracker.run_command(session, "python -c \"import nonexistent_xyz\"")
    assert ok is False
    assert session.record.errors_seen


# ── self-repair loop ─────────────────────────────────────────────────────────

class _StubFixer:
    """Never produces a usable patch — forces the loop to exhaust attempts."""

    url = "stub"

    def is_available(self) -> bool:
        return True

    def suggest_fix(self, *args, **kwargs):
        return None


def test_repair_loop_stops_at_max_iterations(tmp_path: Path):
    store = LearningStore(tmp_path / "learning.db")
    tracker = CodingSessionTracker(store)
    retriever = LessonRetriever(store)
    loop = SelfRepairLoop(tracker, retriever, fixer=_StubFixer(), max_iterations=3)

    session = tracker.start("run a command that always fails")
    outcome = loop.run(session, "python -c \"import nonexistent_xyz\"", target_file=tmp_path / "x.py")

    assert outcome.success is False
    assert len(outcome.attempts) <= 3
    assert store.get(session.record.task_id) is not None


def test_repair_loop_succeeds_immediately(tmp_path: Path):
    store = LearningStore(tmp_path / "learning.db")
    tracker = CodingSessionTracker(store)
    retriever = LessonRetriever(store)
    loop = SelfRepairLoop(tracker, retriever, fixer=_StubFixer(), max_iterations=3)

    session = tracker.start("say hello")
    outcome = loop.run(session, "echo hello")

    assert outcome.success is True
    assert outcome.final_status == "success"
    assert len(outcome.attempts) == 1


def test_repair_loop_without_target_file_stops_after_first_failure(tmp_path: Path):
    store = LearningStore(tmp_path / "learning.db")
    tracker = CodingSessionTracker(store)
    retriever = LessonRetriever(store)
    loop = SelfRepairLoop(tracker, retriever, fixer=_StubFixer(), max_iterations=3)

    session = tracker.start("run a command that always fails, no target file")
    outcome = loop.run(session, "python -c \"import nonexistent_xyz\"")

    assert outcome.success is False
    assert len(outcome.attempts) == 1


# ── practice mode ────────────────────────────────────────────────────────────

def test_practice_mode_reports_when_gemini_unavailable(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("VESPER_GEMINI_API_KEY", raising=False)
    store = LearningStore(tmp_path / "learning.db")
    fixer = GeminiFixer()
    practice = PracticeMode(tmp_path / "sandbox", store, fixer=fixer)

    result = practice.run("Build a small FastAPI health endpoint and test it")
    assert "could not run" in result or "Gemini API is not configured" in result
    records = store.all_records()
    assert records and records[0].final_status == "failed"
