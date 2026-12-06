"""WorkflowSkill: voice-command facade over recorder, store and replayer."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from vesper_os.core.permissions import PermissionCenter
from vesper_os.core.skill_registry import SkillManifest, SkillRegistry

from .recorder import WorkflowRecorder
from .replay import WorkflowReplayer
from .workflow_store import WorkflowStore

log = logging.getLogger("vesper_os.workflow_skill")

COMMAND_PATTERNS = [
    r"\bstart recording workflow\b",
    r"\bstop recording workflow\b",
    r"\bsave this workflow as (?P<name>.+)$",
    r"\brun workflow (?P<name>.+)$",
    r"\bshow (?:my )?workflows\b",
    r"\bdelete workflow (?P<name>.+)$",
    r"\bpreview workflow (?P<name>.+)$",
    r"\bdry run workflow (?P<name>.+)$",
]


class WorkflowSkill:
    def __init__(self, runtime_dir: str | Path, permissions: PermissionCenter,
                 handlers: dict | None = None):
        self.store = WorkflowStore(Path(runtime_dir).expanduser() / "workflows")
        self.recorder = WorkflowRecorder()
        self.replayer = WorkflowReplayer(permissions, handlers=handlers)
        self._pending_plan = None

    def manifest(self) -> SkillManifest:
        return SkillManifest(
            name="WorkflowSkill",
            description="Record repeated multi-step actions and replay them later.",
            command_patterns=COMMAND_PATTERNS,
            permissions_required=["run_safe_commands", "open_apps"],
            actions=["start_recording", "stop_recording", "save_workflow", "run_workflow", "list_workflows", "delete_workflow"],
            ui={"icon": "workflow", "mode": "workflow"},
        )

    def register(self, registry: SkillRegistry) -> None:
        registry.register(self.manifest())

    def handle(self, utterance: str) -> str | None:
        text = utterance.strip().lower()

        if re.search(r"\bstart recording workflow\b", text):
            return self.recorder.start()

        if re.search(r"\bstop recording workflow\b", text):
            plan = self.recorder.stop()
            if plan is None:
                return "I wasn't recording a workflow, Sir."
            self._pending_plan = plan
            if not plan.steps:
                return "Recording stopped, but no steps were captured, so there's nothing to save."
            return (f"Recording stopped: {len(plan.steps)} step(s) captured. "
                    f"Say 'save this workflow as <name>' to store it.")

        m = re.search(r"\bsave this workflow as (?P<name>.+)$", text)
        if m:
            plan = self._pending_plan
            if plan is None:
                return "There's no just-recorded workflow to save, Sir. Record one first."
            plan.name = m.group("name").strip()
            plan.touch()
            self.store.save(plan)
            self._pending_plan = None
            return f"Saved workflow {plan.name!r} with {len(plan.steps)} step(s)."

        if re.search(r"\bshow (?:my )?workflows\b", text):
            return self._list_workflows()

        m = re.search(r"\bdelete workflow (?P<name>.+)$", text)
        if m:
            name = m.group("name").strip()
            return f"Deleted workflow {name!r}." if self.store.delete(name) else f"No workflow named {name!r} found."

        m = re.search(r"\b(?:preview|dry run) workflow (?P<name>.+)$", text)
        if m:
            name = m.group("name").strip()
            plan = self.store.load(name)
            if plan is None:
                return f"No workflow named {name!r} found."
            return self.replayer.dry_run(plan).format()

        m = re.search(r"\brun workflow (?P<name>.+)$", text)
        if m:
            name = m.group("name").strip()
            plan = self.store.load(name)
            if plan is None:
                return f"No workflow named {name!r} found."
            summary = self.replayer.run(plan)
            self.store.save(plan)
            return summary.format()

        return None

    def _list_workflows(self) -> str:
        plans = self.store.list_workflows()
        if not plans:
            return "You have no saved workflows yet, Sir."
        lines = [f"- {p.name} ({len(p.steps)} step(s), last run: {p.last_run_status})" for p in plans]
        return "Saved workflows:\n" + "\n".join(lines)
