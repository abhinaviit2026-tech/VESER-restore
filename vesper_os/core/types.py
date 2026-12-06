"""Plan data model — the structured output of the planner.

A :class:`Plan` is a small DAG of :class:`PlanStep` objects. Each step calls one
tool; its ``args`` may reference the outputs of earlier steps using
``${stepN.field}`` placeholders, which the executor substitutes at run time. The
``speak_template`` is the final voice reply, and may itself reference outputs.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

OnError = Literal["abort", "skip", "retry"]

#: Matches ``${step1.url}`` / ``${news.value}`` anywhere inside a string.
REF_RE = re.compile(r"\$\{([A-Za-z_][\w]*)\.([A-Za-z_][\w]*)\}")


@dataclass
class PlanStep:
    id: str
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)
    output_var: str = ""
    on_error: OnError = "retry"

    def __post_init__(self) -> None:
        if not self.output_var:
            self.output_var = self.id

    def referenced_steps(self) -> set[str]:
        """Step ids/vars referenced via ``${...}`` anywhere in this step's args."""
        found: set[str] = set()

        def walk(v: Any) -> None:
            if isinstance(v, str):
                found.update(m.group(1) for m in REF_RE.finditer(v))
            elif isinstance(v, dict):
                for x in v.values():
                    walk(x)
            elif isinstance(v, (list, tuple)):
                for x in v:
                    walk(x)

        walk(self.args)
        return found

    @classmethod
    def from_dict(cls, d: dict) -> "PlanStep":
        return cls(
            id=str(d.get("id") or d.get("step") or ""),
            tool=str(d.get("tool", "")),
            args=dict(d.get("args") or {}),
            depends_on=[str(x) for x in (d.get("depends_on") or [])],
            output_var=str(d.get("output_var") or ""),
            on_error=d.get("on_error", "retry"),
        )


@dataclass
class Plan:
    steps: list[PlanStep] = field(default_factory=list)
    speak_template: str = ""
    clarify: str | None = None
    source: str = "planner"          # "planner" | "saved-workflow" | "fallback"

    def is_empty(self) -> bool:
        return not self.steps and not self.clarify

    def tool_names(self) -> list[str]:
        return [s.tool for s in self.steps]

    @classmethod
    def from_dict(cls, d: dict) -> "Plan":
        steps = [PlanStep.from_dict(s) for s in (d.get("steps") or [])]
        # Auto-id any steps the LLM forgot to name.
        for i, s in enumerate(steps, 1):
            if not s.id:
                s.id = f"step{i}"
                if not s.output_var:
                    s.output_var = s.id
        return cls(
            steps=steps,
            speak_template=str(d.get("speak_template") or ""),
            clarify=(d.get("clarify") or None),
            source=str(d.get("source") or "planner"),
        )

    @classmethod
    def from_json(cls, raw: str) -> "Plan":
        """Parse a plan from a (possibly fenced) JSON blob produced by the LLM."""
        return cls.from_dict(_extract_json(raw))

    def to_dict(self) -> dict:
        return {
            "steps": [
                {
                    "id": s.id,
                    "tool": s.tool,
                    "args": s.args,
                    "depends_on": s.depends_on,
                    "output_var": s.output_var,
                    "on_error": s.on_error,
                }
                for s in self.steps
            ],
            "speak_template": self.speak_template,
            "clarify": self.clarify,
            "source": self.source,
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)


def _extract_json(raw: str) -> dict:
    """Best-effort extraction of a JSON object from an LLM response."""
    if not raw:
        return {}
    text = raw.strip()
    # Strip ```json … ``` fences if present.
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # Fallback: grab the outermost {...} span.
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return {}
    return {}
