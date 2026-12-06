"""Coding session tracker: wraps a coding task end-to-end for Vesper Forge.

Safety: never deletes files, only records paths that are read/changed (the
caller performs the actual edits); commands are run through the existing
:class:`~vesper_os.connectors.terminal.connector.TerminalConnector`, which
already enforces an allowlist/denylist.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from vesper_os.connectors.terminal.connector import TerminalConnector

from .models import CodingRecord
from .storage import LearningStore

log = logging.getLogger("vesper_os.forge.session")


class CodingSession:
    """One in-flight coding task. Call :meth:`finish` to persist the lesson."""

    def __init__(self, task_id: str, user_request: str, tags: list[str] | None = None):
        self.record = CodingRecord(
            task_id=task_id,
            timestamp=datetime.now().isoformat(timespec="seconds"),
            user_request=user_request,
            tags=tags or [],
        )

    def set_plan(self, plan: str) -> None:
        self.record.initial_plan = plan

    def read_file(self, path: str) -> None:
        if path not in self.record.files_read:
            self.record.files_read.append(path)

    def change_file(self, path: str) -> None:
        if path not in self.record.files_changed:
            self.record.files_changed.append(path)

    def set_diff_summary(self, summary: str) -> None:
        self.record.diff_summary = summary[:4000]

    def record_command(self, command: str, output: str) -> None:
        self.record.commands_run.append(command)
        self.record.command_outputs.append(output[:2000])

    def record_error(self, error_text: str) -> None:
        self.record.errors_seen.append(error_text[:2000])

    def record_fix_attempt(self, description: str) -> None:
        self.record.fixes_attempted.append(description)

    def set_root_cause(self, analysis: str) -> None:
        self.record.root_cause_analysis = analysis

    def finish(
        self,
        final_status: str,
        final_fix: str = "",
        test_results: str = "",
        lesson_learned: str = "",
        reusable_pattern: str = "",
        when_to_reuse: str = "",
        confidence_score: float = 0.0,
    ) -> CodingRecord:
        self.record.final_status = final_status
        self.record.final_fix = final_fix
        self.record.test_results = test_results
        self.record.lesson_learned = lesson_learned
        self.record.reusable_pattern = reusable_pattern
        self.record.when_to_reuse = when_to_reuse
        self.record.confidence_score = max(0.0, min(1.0, confidence_score))
        return self.record


class CodingSessionTracker:
    """Owns the terminal connector and the learning store for a run of sessions."""

    def __init__(self, store: LearningStore, terminal: TerminalConnector | None = None):
        self.store = store
        self.terminal = terminal or TerminalConnector()
        if not getattr(self.terminal, "allow", None):
            self.terminal.on_load()
        self._active: dict[str, CodingSession] = {}

    def start(self, user_request: str, tags: list[str] | None = None, task_id: str | None = None) -> CodingSession:
        tid = task_id or uuid.uuid4().hex[:12]
        session = CodingSession(tid, user_request, tags)
        self._active[tid] = session
        log.info("forge session started: %s (%s)", tid, user_request[:80])
        return session

    def get(self, task_id: str) -> CodingSession | None:
        return self._active.get(task_id)

    def run_command(self, session: CodingSession, command: str, cwd: str = "", timeout: int = 60) -> tuple[bool, str]:
        result = self.terminal._run(command, cwd=cwd, timeout=timeout)
        output = result.value or ""
        session.record_command(command, output)
        if not result.ok:
            session.record_error(output or result.error or "command failed")
        return result.ok, output

    def end(self, session: CodingSession, **finish_kwargs) -> CodingRecord:
        record = session.finish(**finish_kwargs)
        self.store.save(record)
        self._active.pop(record.task_id, None)
        log.info("forge session ended: %s -> %s", record.task_id, record.final_status)
        return record
