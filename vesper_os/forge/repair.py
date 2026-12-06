"""Self-repair loop: run a command, and if it fails, retrieve past lessons,
ask Gemini for a fix, apply it, and retry — up to ``max_iterations`` times.

This never makes unlimited changes and never overwrites files the caller
didn't explicitly hand over as the "target file" for this repair.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from .errors import build_error_lesson, classify_error
from .gemini_fixer import GeminiFixer, extract_code_block
from .retrieval import LessonRetriever
from .session import CodingSession, CodingSessionTracker

log = logging.getLogger("vesper_os.forge.repair")

DEFAULT_MAX_ITERATIONS = 3


@dataclass
class RepairAttempt:
    iteration: int
    command_output: str
    error_signature: str = ""
    fix_applied: bool = False
    fix_summary: str = ""


@dataclass
class RepairOutcome:
    success: bool
    attempts: list[RepairAttempt] = field(default_factory=list)
    final_status: str = "failed"  # "success" | "failed" | "partial"

    def format(self) -> str:
        lines = [f"Self-repair {'succeeded' if self.success else 'stopped'} after {len(self.attempts)} attempt(s):"]
        for a in self.attempts:
            lines.append(
                f"  {a.iteration}. error={a.error_signature or '-'} "
                f"fix_applied={a.fix_applied} {a.fix_summary}"
            )
        return "\n".join(lines)


class SelfRepairLoop:
    def __init__(
        self,
        tracker: CodingSessionTracker,
        retriever: LessonRetriever,
        fixer: GeminiFixer | None = None,
        max_iterations: int = DEFAULT_MAX_ITERATIONS,
    ):
        self.tracker = tracker
        self.retriever = retriever
        self.fixer = fixer or GeminiFixer()
        self.max_iterations = max_iterations

    def run(
        self,
        session: CodingSession,
        command: str,
        target_file: str | Path | None = None,
        cwd: str = "",
    ) -> RepairOutcome:
        """Run ``command`` up to ``max_iterations`` times, attempting a fix to
        ``target_file`` between attempts when it fails.

        If ``target_file`` is not given, no patch is applied — the loop still
        retries (in case of transient failures) but otherwise just records
        each failure as a lesson and stops.
        """
        outcome = RepairOutcome(success=False)
        target_path = Path(target_file).expanduser() if target_file else None

        for i in range(1, self.max_iterations + 1):
            ok, output = self.tracker.run_command(session, command, cwd=cwd)
            if ok:
                outcome.attempts.append(RepairAttempt(i, output))
                outcome.success = True
                outcome.final_status = "success"
                self._save_success_lesson(session, command, i)
                return outcome

            signature, cause = classify_error(output)
            session.set_root_cause(cause)
            attempt = RepairAttempt(i, output, error_signature=signature)

            if i == self.max_iterations or target_path is None:
                attempt.fix_summary = "no more attempts" if i == self.max_iterations else "no target file to patch"
                outcome.attempts.append(attempt)
                break

            fixed = self._attempt_fix(session, command, output, target_path)
            attempt.fix_applied = fixed
            attempt.fix_summary = "patch applied" if fixed else "no fix generated"
            outcome.attempts.append(attempt)
            if not fixed:
                break

        outcome.final_status = "partial" if any(a.fix_applied for a in outcome.attempts) else "failed"
        self._save_failure_lesson(session, command, outcome)
        return outcome

    def _attempt_fix(self, session: CodingSession, command: str, error_output: str, target_path: Path) -> bool:
        lessons = self.retriever.get_relevant_lessons(f"{command} {error_output}", limit=5)
        lesson_texts = [l.lesson_learned for l in lessons if l.lesson_learned]

        reply = self.fixer.suggest_fix(session.record.user_request, error_output, lesson_texts)
        if not reply:
            session.record_fix_attempt("Gemini unavailable; no automatic fix generated.")
            return False

        code = extract_code_block(reply)
        if not code:
            session.record_fix_attempt(f"Gemini replied without a code block: {reply[:200]}")
            return False

        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_text(code, encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            session.record_fix_attempt(f"Failed to write patch to {target_path}: {e}")
            return False

        session.change_file(str(target_path))
        session.record_fix_attempt(f"Applied Gemini-suggested patch to {target_path}")
        return True

    def _save_success_lesson(self, session: CodingSession, command: str, iterations: int) -> None:
        lesson = f"Command {command!r} succeeded after {iterations} attempt(s)."
        self.tracker.end(
            session,
            final_status="success",
            final_fix=session.record.fixes_attempted[-1] if session.record.fixes_attempted else "",
            test_results=f"'{command}' passed on attempt {iterations}",
            lesson_learned=lesson,
            reusable_pattern=session.record.root_cause_analysis,
            when_to_reuse=f"Same command/error pattern for: {session.record.user_request}",
            confidence_score=0.9 if iterations == 1 else 0.6,
        )

    def _save_failure_lesson(self, session: CodingSession, command: str, outcome: RepairOutcome) -> None:
        last_error = session.record.errors_seen[-1] if session.record.errors_seen else ""
        error_lesson = build_error_lesson(
            last_error,
            file_involved=session.record.files_changed[-1] if session.record.files_changed else "",
            fix_attempted="; ".join(session.record.fixes_attempted),
            fix_worked=False,
        )
        self.tracker.end(
            session,
            final_status=outcome.final_status,
            test_results=f"'{command}' still failing after {len(outcome.attempts)} attempt(s)",
            lesson_learned=error_lesson.likely_cause,
            reusable_pattern=f"Signature: {error_lesson.error_signature}",
            when_to_reuse=f"When the same error signature appears for: {session.record.user_request}",
            confidence_score=0.3,
        )
