"""
Automation Animation Event Emitter — the brain behind VESPER's live automation UI.

When VESPER executes a multi-step plan, this module emits structured events that
the UI renders as a gorgeous step-by-step animation:

  ┌─────────────┐    ┌─────────────┐    ┌─────────────┐
  │ 🔍 Search   │───▶│ 📝 Summarize│───▶│ 📤 Send     │
  │  ████████░░ │    │  ░░░░░░░░░░ │    │  ░░░░░░░░░░ │
  │  Running... │    │  Waiting    │    │  Waiting    │
  └─────────────┘    └─────────────┘    └─────────────┘

Events are broadcast over the UIBridge WebSocket, so the React frontend can
render animated cards, progress bars, success/fail indicators, and tool icons.
"""

from __future__ import annotations

import time
from typing import Any, Callable

# ── Tool → emoji icon mapping ────────────────────────────────────────────────
# Keys are matched as prefixes against the tool name, so "web.search" hits "web",
# "browser.task" hits "browser", etc.  The UI can override these client-side.

TOOL_ICONS: dict[str, str] = {
    "web": "🌐",
    "browser": "🔍",
    "browser_use": "🌐",
    "llm": "🧠",
    "github": "🐙",
    "slack": "💬",
    "google": "📊",
    "filesystem": "📁",
    "desktop": "🖥️",
    "youtube": "▶️",
    "discord": "🎮",
    "docker": "🐳",
    "terminal": "⌨️",
    "notion": "📝",
    "meta": "📱",
    "windows_agent": "🪟",
    "researcher": "🔬",
    "openhands": "👨‍💻",
    "temporal": "⏱️",
    "qdrant": "🧲",
    "ext": "🔌",
}

_DEFAULT_ICON = "⚙️"


def _icon_for(tool_name: str) -> str:
    """Return the best-matching emoji for *tool_name* by prefix lookup."""
    # Exact match first, then longest-prefix match.
    if tool_name in TOOL_ICONS:
        return TOOL_ICONS[tool_name]
    best, best_len = _DEFAULT_ICON, 0
    for prefix, icon in TOOL_ICONS.items():
        if tool_name.startswith(prefix) and len(prefix) > best_len:
            best, best_len = icon, len(prefix)
    return best


def _iso_now() -> str:
    """UTC ISO-8601 timestamp string."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class AutomationAnimator:
    """Emits structured automation-animation events via a broadcast function.

    Parameters
    ----------
    broadcast_fn:
        A callable that accepts a single ``dict`` payload and delivers it
        (as JSON) to every connected WebSocket client.  Provided by
        :pyclass:`UIBridge.broadcast`.
    """

    def __init__(self, broadcast_fn: Callable[[dict], None]) -> None:
        self._broadcast = broadcast_fn

    # ── plan lifecycle ────────────────────────────────────────────────────────

    def start_plan(self, plan_id: str, steps: list[dict], utterance: str) -> None:
        """Emit ``plan_started`` with the full step manifest.

        *steps* should be a list of dicts, each containing at minimum
        ``{"step_id": "...", "tool_name": "..."}``.  Extra keys are passed
        through so the UI can render argument previews etc.
        """
        enriched = []
        for s in steps:
            enriched.append({
                **s,
                "tool_icon": _icon_for(s.get("tool_name", "")),
                "status": "waiting",
            })
        self._emit("plan_started", plan_id, {
            "utterance": utterance,
            "steps": enriched,
            "total_steps": len(steps),
        })

    def start_step(self, plan_id: str, step_id: str,
                   tool_name: str, args: dict[str, Any]) -> None:
        """Emit ``step_started`` when a step begins execution."""
        self._emit("step_started", plan_id, {
            "step_id": step_id,
            "tool_name": tool_name,
            "tool_icon": _icon_for(tool_name),
            "args": args,
            "progress": 0.0,
            "message": f"Running {tool_name}…",
            "status": "running",
        })

    def update_step_progress(self, plan_id: str, step_id: str,
                             progress: float, message: str) -> None:
        """Emit ``step_progress`` with a 0.0 → 1.0 progress fraction."""
        self._emit("step_progress", plan_id, {
            "step_id": step_id,
            "progress": max(0.0, min(1.0, progress)),
            "message": message,
            "status": "running",
        })

    def complete_step(self, plan_id: str, step_id: str,
                      result: dict[str, Any], duration_ms: float) -> None:
        """Emit ``step_completed`` on success."""
        self._emit("step_completed", plan_id, {
            "step_id": step_id,
            "result": result,
            "duration_ms": round(duration_ms, 1),
            "progress": 1.0,
            "status": "completed",
        })

    def fail_step(self, plan_id: str, step_id: str,
                  error: str, duration_ms: float) -> None:
        """Emit ``step_failed`` on error."""
        self._emit("step_failed", plan_id, {
            "step_id": step_id,
            "error": error,
            "duration_ms": round(duration_ms, 1),
            "status": "failed",
        })

    def complete_plan(self, plan_id: str, reply: str,
                      total_duration_ms: float) -> None:
        """Emit ``plan_completed`` when every step has finished."""
        self._emit("plan_completed", plan_id, {
            "reply": reply,
            "total_duration_ms": round(total_duration_ms, 1),
            "status": "completed",
        })

    # ── internal ──────────────────────────────────────────────────────────────

    def _emit(self, event: str, plan_id: str, data: dict) -> None:
        payload: dict[str, Any] = {
            "type": "automation",
            "event": event,
            "plan_id": plan_id,
            "data": data,
            "timestamp": _iso_now(),
        }
        try:
            self._broadcast(payload)
        except Exception:  # noqa: BLE001 — never let animation crash the pipeline
            pass
