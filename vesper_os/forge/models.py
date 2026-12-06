"""Data model for Vesper Forge learning records."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

Status = str  # "success" | "failed" | "partial"


@dataclass
class CodingRecord:
    task_id: str
    timestamp: str
    user_request: str
    tags: list[str] = field(default_factory=list)
    initial_plan: str = ""
    files_read: list[str] = field(default_factory=list)
    files_changed: list[str] = field(default_factory=list)
    diff_summary: str = ""
    commands_run: list[str] = field(default_factory=list)
    command_outputs: list[str] = field(default_factory=list)
    errors_seen: list[str] = field(default_factory=list)
    root_cause_analysis: str = ""
    fixes_attempted: list[str] = field(default_factory=list)
    final_fix: str = ""
    test_results: str = ""
    final_status: Status = "partial"
    lesson_learned: str = ""
    reusable_pattern: str = ""
    when_to_reuse: str = ""
    confidence_score: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @staticmethod
    def from_dict(data: dict) -> "CodingRecord":
        known = {f for f in CodingRecord.__dataclass_fields__}
        return CodingRecord(**{k: v for k, v in data.items() if k in known})

    # SQLite stores list fields as JSON text; these helpers (de)serialize a row.
    _LIST_FIELDS = (
        "tags", "files_read", "files_changed", "commands_run",
        "command_outputs", "errors_seen", "fixes_attempted",
    )

    def to_row(self) -> dict:
        row = self.to_dict()
        for f in self._LIST_FIELDS:
            row[f] = json.dumps(row[f], ensure_ascii=False)
        return row

    @staticmethod
    def from_row(row: dict) -> "CodingRecord":
        data = dict(row)
        for f in CodingRecord._LIST_FIELDS:
            raw = data.get(f)
            data[f] = json.loads(raw) if raw else []
        return CodingRecord.from_dict(data)


@dataclass
class ErrorLesson:
    error_signature: str
    exact_error: str
    likely_cause: str
    file_involved: str = ""
    fix_attempted: str = ""
    fix_worked: bool = False
    final_solution: str = ""

    def to_dict(self) -> dict:
        return asdict(self)
