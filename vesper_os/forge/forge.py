"""Forge facade: one object wiring storage, retrieval, sessions, repair and practice."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from .gemini_fixer import GeminiFixer
from .practice import PracticeMode
from .repair import SelfRepairLoop
from .retrieval import LessonRetriever
from .session import CodingSessionTracker
from .storage import LearningStore

log = logging.getLogger("vesper_os.forge")

DEFAULT_RUNTIME_SUBDIR = "vesper_forge"


class Forge:
    def __init__(self, runtime_dir: str | Path, embed_fn: Callable | None = None):
        base = Path(runtime_dir).expanduser() / DEFAULT_RUNTIME_SUBDIR
        base.mkdir(parents=True, exist_ok=True)
        self.store = LearningStore(base / "learning.db", base / "logs")
        self.retriever = LessonRetriever(self.store, embed_fn=embed_fn)
        self.tracker = CodingSessionTracker(self.store)
        self.fixer = GeminiFixer()
        self.repair_loop = SelfRepairLoop(self.tracker, self.retriever, self.fixer)
        self.practice_mode = PracticeMode(base / "sandbox", self.store, self.fixer)

    # ── convenience wrappers used by the CLI / API ──────────────────────────
    def practice(self, task_description: str) -> str:
        return self.practice_mode.run(task_description)

    def lessons(self, query: str, tags: list[str] | None = None, limit: int = 5) -> str:
        records = self.retriever.get_relevant_lessons(query, tags=tags, limit=limit)
        if not records:
            return f"No stored lessons match {query!r} yet."
        lines = [f"Top {len(records)} lesson(s) for {query!r}:"]
        for r in records:
            lines.append(
                f"- [{r.final_status}] {r.user_request[:80]} — {r.lesson_learned or '(no lesson recorded)'}"
            )
        return "\n".join(lines)

    def stats(self) -> dict:
        return self.store.stats()

    def export(self, path: str | Path | None = None) -> str:
        out = self.store.export_jsonl(path)
        return f"Exported {len(self.store.all_records())} record(s) to {out}"
