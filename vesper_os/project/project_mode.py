"""Project Mode: scan a folder and produce builder-focused context."""

from __future__ import annotations

import json
from pathlib import Path

from .scanners import ProjectScan, ProjectScanner


class ProjectMode:
    def __init__(self, scanner: ProjectScanner | None = None):
        self.scanner = scanner or ProjectScanner()
        self.active_scan: ProjectScan | None = None

    def scan_project(self, path: str | Path) -> ProjectScan:
        self.active_scan = self.scanner.scan(path)
        return self.active_scan

    def format_report(self, scan: ProjectScan | None = None) -> str:
        s = scan or self.active_scan
        if not s:
            return "Project Mode is not active yet. Say 'scan this project' first."
        safe_commands = s.commands + s.test_commands
        sections = [
            ("Project summary", f"Root: {s.root}\nType: {', '.join(s.project_type)}"),
            ("Tech stack", ", ".join(s.tech_stack or ["Unknown"])),
            ("Important files", self._bullets(s.important_files or s.entry_points or s.readmes)),
            ("Problems found", self._bullets(s.problems or ["No obvious structural problems found."])),
            ("Recommended next actions", self._bullets(self._recommendations(s))),
            ("Safe commands to run", self._bullets(safe_commands or ["No safe commands detected."])),
        ]
        return "\n\n".join(f"## {title}\n{body}" for title, body in sections)

    def todos_report(self, scan: ProjectScan | None = None) -> str:
        s = scan or self.active_scan
        if not s:
            return "Project Mode is not active yet."
        if not s.todos:
            return "No TODO/FIXME comments found in the scanned project."
        lines = [f"- {t['path']}:{t['line']} - {t['text']}" for t in s.todos[:40]]
        return "TODO/FIXME comments:\n" + "\n".join(lines)

    def broken_report(self, scan: ProjectScan | None = None) -> str:
        s = scan or self.active_scan
        if not s:
            return "Project Mode is not active yet."
        parts = [
            "What looks broken or risky:",
            self._bullets(s.problems or ["No clear breakage detected from static scan."]),
        ]
        if s.git_status:
            parts.append("\nGit status snapshot:\n" + s.git_status[:1200])
        return "\n".join(parts)

    def patch_plan(self, scan: ProjectScan | None = None) -> str:
        s = scan or self.active_scan
        if not s:
            return "Project Mode is not active yet."
        return "\n".join(
            [
                "Safe patch plan:",
                self._bullets(
                    [
                        "Create/keep a backup before touching files.",
                        "Run detected tests before edits: " + (", ".join(s.test_commands) if s.test_commands else "no test command detected"),
                        "Fix one problem at a time and verify after each patch.",
                        "Do not print .env values; only check key presence.",
                        "Use dry-run previews for deletes, package installs, pushes, and process kills.",
                    ]
                ),
            ]
        )

    def save_context(self, path: str | Path) -> Path:
        if not self.active_scan:
            raise RuntimeError("No active project scan to save.")
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(self.active_scan.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        return out

    def _recommendations(self, s: ProjectScan) -> list[str]:
        recs = []
        if s.test_commands:
            recs.append(f"Run tests: {s.test_commands[0]}")
        if s.todos:
            recs.append("Review TODO/FIXME list and convert active ones into tasks.")
        if s.env_files:
            recs.append("Verify required environment keys exist without exposing values.")
        if "No README found." in s.problems:
            recs.append("Add a README with setup, run, and test commands.")
        if not recs:
            recs.append("Use Project Mode context before making the next code change.")
        return recs

    @staticmethod
    def _bullets(items: list[str]) -> str:
        return "\n".join(f"- {x}" for x in items)
