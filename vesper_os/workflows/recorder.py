"""Workflow Recorder: captures high-level actions while recording is active."""

from __future__ import annotations

import logging

from .models import WorkflowPlan, WorkflowStep

log = logging.getLogger("vesper_os.workflow_recorder")


class WorkflowRecorder:
    """Records a sequence of high-level steps.

    Other subsystems (app launcher, browser automation, terminal connector,
    messaging skills) call :meth:`record_step` whenever they perform an action
    and recording is active, instead of the recorder polling raw input. This
    keeps captured plans human-readable and portable (no raw mouse/keyboard
    coordinates) as required by the workflow spec.
    """

    def __init__(self):
        self._active = False
        self._name: str | None = None
        self._steps: list[WorkflowStep] = []
        self._description = ""

    @property
    def is_recording(self) -> bool:
        return self._active

    def start(self, name: str | None = None, description: str = "") -> str:
        if self._active:
            return f"Already recording workflow {self._name!r}, Sir. Say 'stop recording workflow' first."
        self._active = True
        self._name = name
        self._description = description
        self._steps = []
        log.info("workflow recording started (name=%s)", name)
        return "Recording started. I'll capture each action until you say 'stop recording workflow'."

    def record_step(self, kind: str, params: dict | None = None, note: str = "") -> None:
        if not self._active:
            return
        self._steps.append(WorkflowStep(kind=kind, params=params or {}, note=note))

    def stop(self) -> WorkflowPlan | None:
        if not self._active:
            return None
        self._active = False
        plan = WorkflowPlan(
            name=self._name or "untitled_workflow",
            description=self._description,
            steps=self._steps,
        )
        log.info("workflow recording stopped: %d step(s)", len(plan.steps))
        self._steps = []
        self._name = None
        return plan

    def discard(self) -> None:
        self._active = False
        self._steps = []
        self._name = None

    def preview(self) -> str:
        if not self._active:
            return "Not currently recording a workflow."
        if not self._steps:
            return "Recording... no steps captured yet."
        lines = [f"{i + 1}. {s.describe()}" for i, s in enumerate(self._steps)]
        return "Recording so far:\n" + "\n".join(lines)
