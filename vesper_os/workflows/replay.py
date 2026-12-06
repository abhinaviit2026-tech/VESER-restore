"""Workflow Replay Engine: dry-run preview, permission gating, retry, logging."""

from __future__ import annotations

import logging
import subprocess
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from vesper_os.core.permissions import PermissionCenter, PermissionRequest

from .models import RISKY_STEP_KINDS, WorkflowPlan, WorkflowRunResult, WorkflowStep

log = logging.getLogger("vesper_os.workflow_replay")

StepHandler = Callable[[WorkflowStep, dict], str]


@dataclass
class ReplaySummary:
    plan_name: str
    dry_run: bool
    results: list[WorkflowRunResult] = field(default_factory=list)

    def format(self) -> str:
        header = f"Workflow {'dry-run' if self.dry_run else 'run'} — {self.plan_name}"
        lines = [header]
        for r in self.results:
            lines.append(f"{r.step_index + 1}. [{r.status}] {r.kind}: {r.detail}")
        ok = sum(1 for r in self.results if r.status == "ok")
        failed = sum(1 for r in self.results if r.status == "failed")
        skipped = sum(1 for r in self.results if r.status == "skipped")
        lines.append(f"\nSummary: {ok} ok, {failed} failed, {skipped} skipped, {len(self.results)} total.")
        return "\n".join(lines)

    @property
    def overall_status(self) -> str:
        if any(r.status == "failed" for r in self.results):
            return "failed"
        if self.dry_run:
            return "dry_run"
        return "ok"


class WorkflowReplayer:
    """Replays a :class:`WorkflowPlan`, one step at a time.

    Risky steps (``run_command``, ``send_message``) are always routed through
    the :class:`PermissionCenter`; other steps are treated as low risk. Callers
    may supply custom handlers per step kind (e.g. to hook real browser
    automation or the WhatsApp skill) via ``handlers``; unhandled kinds fall
    back to built-in best-effort behaviour (open app/url/file, run command).
    """

    def __init__(self, permissions: PermissionCenter, handlers: dict[str, StepHandler] | None = None,
                 max_retries: int = 1):
        self.permissions = permissions
        self.handlers = handlers or {}
        self.max_retries = max_retries

    def dry_run(self, plan: WorkflowPlan, variables: dict | None = None) -> ReplaySummary:
        return self._run(plan, variables or {}, dry_run=True)

    def run(self, plan: WorkflowPlan, variables: dict | None = None,
            confirm_risky: Callable[[WorkflowStep], bool] | None = None) -> ReplaySummary:
        return self._run(plan, variables or {}, dry_run=False, confirm_risky=confirm_risky)

    def _run(self, plan: WorkflowPlan, variables: dict, dry_run: bool,
              confirm_risky: Callable[[WorkflowStep], bool] | None = None) -> ReplaySummary:
        merged_vars = {**plan.variables, **variables}
        summary = ReplaySummary(plan_name=plan.name, dry_run=dry_run)
        for idx, step in enumerate(plan.steps):
            step = self._substitute(step, merged_vars)
            result = self._run_step(idx, step, dry_run, confirm_risky)
            summary.results.append(result)
            if result.status == "failed":
                log.warning("workflow %s step %d failed: %s", plan.name, idx, result.detail)
        plan.last_run_status = summary.overall_status
        plan.touch()
        return summary

    def _run_step(self, idx: int, step: WorkflowStep, dry_run: bool,
                   confirm_risky: Callable[[WorkflowStep], bool] | None) -> WorkflowRunResult:
        is_risky = step.kind in RISKY_STEP_KINDS
        if is_risky:
            req = PermissionRequest(
                action_name=step.kind,
                skill_name="WorkflowSkill",
                risk_level="high",
                reason=f"Workflow replay step: {step.describe()}",
                target=str(step.params.get("command") or step.params.get("to") or ""),
                preview=step.describe(),
                rollback_plan="No automatic rollback; re-run or edit the workflow to skip this step.",
            )
            decision = self.permissions.check(req)
            if dry_run or decision.dry_run:
                return WorkflowRunResult(idx, step.kind, "dry_run", step.describe())
            if not decision.allowed:
                return WorkflowRunResult(idx, step.kind, "skipped", f"Denied by permission rule: {decision.reason}")
            if confirm_risky and not confirm_risky(step):
                return WorkflowRunResult(idx, step.kind, "skipped", "User declined confirmation.")

        if dry_run:
            return WorkflowRunResult(idx, step.kind, "dry_run", step.describe())

        attempts = 0
        last_err = ""
        while attempts <= self.max_retries:
            attempts += 1
            try:
                detail = self._execute(step)
                return WorkflowRunResult(idx, step.kind, "ok", detail)
            except Exception as e:  # noqa: BLE001
                last_err = str(e)
                log.debug("workflow step %d attempt %d failed: %s", idx, attempts, last_err)
        return WorkflowRunResult(idx, step.kind, "failed", last_err or "Unknown error")

    def _execute(self, step: WorkflowStep) -> str:
        handler = self.handlers.get(step.kind)
        if handler:
            return handler(step, step.params)

        p = step.params
        if step.kind == "open_url":
            webbrowser.open(p["url"])
            return f"Opened {p['url']}"
        if step.kind == "open_file":
            path = Path(p["path"]).expanduser()
            import os
            os.startfile(path)  # noqa: S606 - user-authorized local file open
            return f"Opened {path}"
        if step.kind == "run_command":
            proc = subprocess.run(p["command"], shell=True, capture_output=True, text=True, timeout=p.get("timeout", 60))
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr.strip()[:300] or f"exit code {proc.returncode}")
            return proc.stdout.strip()[:300] or "Command completed."
        if step.kind == "open_app":
            proc = subprocess.run(["cmd", "/c", "start", "", p["name"]], capture_output=True, text=True)
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr.strip()[:300] or "failed to launch app")
            return f"Launched {p['name']}"
        if step.kind == "generate_report":
            return f"Report step {p.get('name', 'report')} recorded; no built-in generator wired for this step kind."
        if step.kind in ("click_element", "type_text", "send_message"):
            raise RuntimeError(f"No handler registered for step kind {step.kind!r}; wire one via WorkflowReplayer(handlers=...).")
        raise RuntimeError(f"Unknown step kind: {step.kind!r}")

    @staticmethod
    def _substitute(step: WorkflowStep, variables: dict) -> WorkflowStep:
        if not variables:
            return step
        new_params = {}
        for k, v in step.params.items():
            if isinstance(v, str):
                for var_name, var_val in variables.items():
                    v = v.replace(f"{{{var_name}}}", str(var_val))
            new_params[k] = v
        return WorkflowStep(kind=step.kind, params=new_params, note=step.note)
