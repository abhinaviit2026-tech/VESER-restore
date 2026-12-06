"""Phase 1 facade for the AI OS for Builders upgrade."""

from __future__ import annotations

import logging
from pathlib import Path

from .core.permissions import PermissionCenter, PermissionRequest
from .core.skill_registry import SkillManifest, SkillRegistry
from .devheal.doctor import DevEnvironmentDoctor
from .project.project_mode import ProjectMode
from .workflows.workflow_skill import WorkflowSkill

log = logging.getLogger("vesper_os.phase1")


class BuilderOSPhase1:
    def __init__(self, root: str | Path, runtime_dir: str | Path, config: dict | None = None):
        self.root = Path(root).expanduser().resolve()
        self.runtime_dir = Path(runtime_dir).expanduser()
        self.config = config or {}
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.permissions = PermissionCenter(
            self.runtime_dir / "permissions.json",
            default_mode=self.config.get("PERMISSION_DEFAULT_MODE", "ask_every_time"),
        )
        self.skills = SkillRegistry()
        self.project_mode = ProjectMode()
        self.doctor = DevEnvironmentDoctor()
        self.workflow_skill = WorkflowSkill(self.runtime_dir, self.permissions)
        self._register_phase1_skills()

    def _register_phase1_skills(self) -> None:
        self.skills.register(
            SkillManifest(
                name="ProjectSkill",
                description="Scan and summarize the current software project.",
                command_patterns=[
                    r"\bproject mode on\b",
                    r"\bscan this project\b",
                    r"\bsummarize this repo\b",
                    r"\bfind all todos\b",
                    r"\bwhat is broken in this project\b",
                    r"\bmake a safe patch plan\b",
                    r"\brun this project\b",
                ],
                permissions_required=["read_project_files", "run_safe_commands"],
                actions=["scan_project", "summarize_repo", "find_todos", "safe_patch_plan"],
                ui={"icon": "folder-code", "mode": "project"},
            )
        )
        self.skills.register(
            SkillManifest(
                name="DevHealSkill",
                description="Diagnose local development environment issues.",
                command_patterns=[
                    r"\bdiagnose dev environment\b",
                    r"\bfix the project\b",
                    r"\bwhy is startup slow\b",
                    r"\brepair python environment\b",
                    r"\bcheck local models\b",
                    r"\bcheck api keys safely\b",
                ],
                permissions_required=["read_environment", "dry_run_fixes"],
                actions=["diagnose", "check_keys", "check_models"],
                ui={"icon": "stethoscope", "mode": "coding"},
            )
        )
        self.workflow_skill.register(self.skills)

    def handle(self, utterance: str, path: str | None = None) -> str | None:
        match = self.skills.match(utterance)
        if not match:
            return None
        text = utterance.lower()
        project_root = Path(path).expanduser().resolve() if path else self.root
        if match.skill.name == "ProjectSkill":
            return self._handle_project(text, project_root)
        if match.skill.name == "DevHealSkill":
            return self._handle_doctor(project_root)
        if match.skill.name == "WorkflowSkill":
            return self.workflow_skill.handle(utterance)
        return None

    def _handle_project(self, text: str, project_root: Path) -> str:
        req = PermissionRequest(
            action_name="scan_project",
            skill_name="ProjectSkill",
            risk_level="low",
            reason="Read project structure and metadata to build live project context.",
            target=str(project_root),
            preview="Walk files, detect stack, read TODOs, redact env values.",
            rollback_plan="No changes are made.",
        )
        decision = self.permissions.check(req)
        if not decision.allowed and not decision.dry_run:
            return self.permissions.explain_request(req)
        scan = self.project_mode.scan_project(project_root)
        context_path = self.runtime_dir / "project_context.json"
        try:
            self.project_mode.save_context(context_path)
        except Exception as e:  # noqa: BLE001
            log.debug("could not save project context: %s", e)
        if "todo" in text:
            return self.project_mode.todos_report(scan)
        if "broken" in text:
            return self.project_mode.broken_report(scan)
        if "patch plan" in text:
            return self.project_mode.patch_plan(scan)
        if "run this project" in text:
            commands = scan.commands or ["No run command detected."]
            return "Safe run commands detected:\n" + "\n".join(f"- {c}" for c in commands)
        return self.project_mode.format_report(scan)

    def _handle_doctor(self, project_root: Path) -> str:
        req = PermissionRequest(
            action_name="diagnose",
            skill_name="DevHealSkill",
            risk_level="low",
            reason="Check local tooling, ports, packages, and key presence without exposing secrets.",
            target=str(project_root),
            preview="Read config files, inspect PATH, test known local ports.",
            rollback_plan="No changes are made.",
        )
        decision = self.permissions.check(req)
        if not decision.allowed and not decision.dry_run:
            return self.permissions.explain_request(req)
        return self.doctor.diagnose(project_root).format()

    def architecture_summary(self) -> str:
        return (
            "Phase 1 architecture:\n"
            "- Permission Center: JSON-backed firewall for risky actions with dry-run decisions.\n"
            "- Skill Registry: plugin-style manifests with command patterns, permissions, actions and UI metadata.\n"
            "- Project Mode: static scanner for stack, entry points, commands, env-key presence, git status and TODOs.\n"
            "- Dev Environment Doctor: local diagnostics for Python, npm, ports, API key presence and common packages.\n"
            "- Workflow Recorder/Replay: records high-level actions into named JSON plans and replays them with dry-run preview, permission gating and retry."
        )
