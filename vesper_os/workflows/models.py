"""Data model for recorded workflows."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime

STEP_KINDS = (
    "open_app",
    "open_url",
    "click_element",
    "type_text",
    "run_command",
    "open_file",
    "generate_report",
    "send_message",
)

# Step kinds that touch the outside world and must be confirmed before replay,
# even if the workflow itself was already approved.
RISKY_STEP_KINDS = {"run_command", "send_message"}


@dataclass
class WorkflowStep:
    kind: str
    params: dict = field(default_factory=dict)
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> "WorkflowStep":
        return WorkflowStep(kind=data["kind"], params=data.get("params") or {}, note=data.get("note", ""))

    def describe(self) -> str:
        p = self.params
        if self.kind == "open_app":
            return f"Open app: {p.get('name', '?')}"
        if self.kind == "open_url":
            return f"Open URL: {p.get('url', '?')}"
        if self.kind == "click_element":
            return f"Click element: {p.get('selector', p.get('label', '?'))}"
        if self.kind == "type_text":
            return f"Type text into {p.get('target', 'focused field')}: {p.get('text', '')[:60]!r}"
        if self.kind == "run_command":
            return f"Run command: {p.get('command', '?')}"
        if self.kind == "open_file":
            return f"Open file: {p.get('path', '?')}"
        if self.kind == "generate_report":
            return f"Generate report: {p.get('name', 'report')}"
        if self.kind == "send_message":
            return f"Send message via {p.get('channel', '?')} to {p.get('to', '?')}"
        return f"{self.kind}: {p}"


@dataclass
class WorkflowRunResult:
    step_index: int
    kind: str
    status: str  # "ok" | "skipped" | "failed" | "dry_run"
    detail: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class WorkflowPlan:
    name: str
    description: str = ""
    steps: list[WorkflowStep] = field(default_factory=list)
    required_permissions: list[str] = field(default_factory=list)
    variables: dict = field(default_factory=dict)
    last_run_status: str = "never_run"
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    def to_dict(self) -> dict:
        d = asdict(self)
        d["steps"] = [s.to_dict() for s in self.steps]
        return d

    @staticmethod
    def from_dict(data: dict) -> "WorkflowPlan":
        plan = WorkflowPlan(
            name=data["name"],
            description=data.get("description", ""),
            steps=[WorkflowStep.from_dict(s) for s in data.get("steps", [])],
            required_permissions=data.get("required_permissions", []),
            variables=data.get("variables", {}),
            last_run_status=data.get("last_run_status", "never_run"),
            created_at=data.get("created_at", datetime.now().isoformat(timespec="seconds")),
            updated_at=data.get("updated_at", datetime.now().isoformat(timespec="seconds")),
        )
        return plan

    def touch(self) -> None:
        self.updated_at = datetime.now().isoformat(timespec="seconds")
