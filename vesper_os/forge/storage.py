"""SQLite-backed learning memory store, with JSONL export/import for backups."""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path

from .models import CodingRecord

log = logging.getLogger("vesper_os.forge.storage")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS coding_records (
    task_id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    user_request TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '[]',
    initial_plan TEXT NOT NULL DEFAULT '',
    files_read TEXT NOT NULL DEFAULT '[]',
    files_changed TEXT NOT NULL DEFAULT '[]',
    diff_summary TEXT NOT NULL DEFAULT '',
    commands_run TEXT NOT NULL DEFAULT '[]',
    command_outputs TEXT NOT NULL DEFAULT '[]',
    errors_seen TEXT NOT NULL DEFAULT '[]',
    root_cause_analysis TEXT NOT NULL DEFAULT '',
    fixes_attempted TEXT NOT NULL DEFAULT '[]',
    final_fix TEXT NOT NULL DEFAULT '',
    test_results TEXT NOT NULL DEFAULT '',
    final_status TEXT NOT NULL DEFAULT 'partial',
    lesson_learned TEXT NOT NULL DEFAULT '',
    reusable_pattern TEXT NOT NULL DEFAULT '',
    when_to_reuse TEXT NOT NULL DEFAULT '',
    confidence_score REAL NOT NULL DEFAULT 0.0
);
CREATE INDEX IF NOT EXISTS idx_coding_records_status ON coding_records(final_status);
CREATE INDEX IF NOT EXISTS idx_coding_records_timestamp ON coding_records(timestamp);
"""

_COLUMNS = [
    "task_id", "timestamp", "user_request", "tags", "initial_plan", "files_read",
    "files_changed", "diff_summary", "commands_run", "command_outputs",
    "errors_seen", "root_cause_analysis", "fixes_attempted", "final_fix",
    "test_results", "final_status", "lesson_learned", "reusable_pattern",
    "when_to_reuse", "confidence_score",
]


class LearningStore:
    """Stores every coding attempt as a :class:`CodingRecord`.

    One SQLite file (default ``vesper_os/runtime/vesper_forge/learning.db``)
    plus append-only JSONL logs under ``.../logs/`` for backup / future
    fine-tuning export.
    """

    def __init__(self, db_path: str | Path, logs_dir: str | Path | None = None):
        self.db_path = Path(db_path).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.logs_dir = Path(logs_dir).expanduser() if logs_dir else self.db_path.parent / "logs"
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def save(self, record: CodingRecord) -> None:
        row = record.to_row()
        placeholders = ", ".join(f":{c}" for c in _COLUMNS)
        columns = ", ".join(_COLUMNS)
        self._conn.execute(
            f"INSERT INTO coding_records ({columns}) VALUES ({placeholders}) "
            f"ON CONFLICT(task_id) DO UPDATE SET "
            + ", ".join(f"{c}=excluded.{c}" for c in _COLUMNS if c != "task_id"),
            row,
        )
        self._conn.commit()
        self._append_jsonl(record)

    def get(self, task_id: str) -> CodingRecord | None:
        cur = self._conn.execute("SELECT * FROM coding_records WHERE task_id = ?", (task_id,))
        row = cur.fetchone()
        return CodingRecord.from_row(dict(row)) if row else None

    def all_records(self) -> list[CodingRecord]:
        cur = self._conn.execute("SELECT * FROM coding_records ORDER BY timestamp DESC")
        return [CodingRecord.from_row(dict(r)) for r in cur.fetchall()]

    def stats(self) -> dict:
        cur = self._conn.execute(
            "SELECT final_status, COUNT(*) AS n FROM coding_records GROUP BY final_status"
        )
        by_status = {r["final_status"]: r["n"] for r in cur.fetchall()}
        total = sum(by_status.values())
        avg_conf = self._conn.execute(
            "SELECT AVG(confidence_score) AS a FROM coding_records"
        ).fetchone()["a"] or 0.0
        return {
            "total_records": total,
            "by_status": by_status,
            "average_confidence": round(avg_conf, 3),
        }

    def _append_jsonl(self, record: CodingRecord) -> None:
        path = self.logs_dir / "learning.jsonl"
        try:
            with path.open("a", encoding="utf-8") as fh:
                fh.write(record.to_json() + "\n")
        except Exception as e:  # noqa: BLE001
            log.warning("could not append to jsonl log: %s", e)

    def export_jsonl(self, path: str | Path | None = None) -> Path:
        out = Path(path).expanduser() if path else self.logs_dir / "export.jsonl"
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8") as fh:
            for record in self.all_records():
                fh.write(record.to_json() + "\n")
        return out

    def import_jsonl(self, path: str | Path) -> int:
        src = Path(path).expanduser()
        count = 0
        with src.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    log.warning("skipping malformed jsonl line in %s", src)
                    continue
                self.save(CodingRecord.from_dict(data))
                count += 1
        return count
