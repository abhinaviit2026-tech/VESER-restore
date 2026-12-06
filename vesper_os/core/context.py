"""ExecutionContext and the memory-aware execution layer (requirement #9).

The context object threads three things through a single command:

1. **Run variables** — the :class:`ToolResult` of every executed step, keyed by
   ``output_var`` *and* ``id``, so ``${step1.url}`` / ``${news.url}`` both work.
2. **User preferences / favourites** — pulled from the existing ChromaDB
   ``MemoryModule`` so missing args can be auto-filled (default Slack channel,
   default WhatsApp contact, etc.).
3. **Saved workflows** — recurring multi-step plans the user has confirmed, so
   "do my morning routine" replays without re-planning.

It deliberately reuses the monolith's ``MemoryModule`` (``pin_memory``,
``recall_summary``, ``get_favourite``) — VESPER OS adds no second memory store.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from .connector import ToolResult
from .types import Plan

log = logging.getLogger("vesper_os.context")

# Memories that hold a saved workflow are prefixed so we can find them again.
_WORKFLOW_TAG = "[vesper-workflow]"


class ExecutionContext:
    def __init__(self, memory=None, settings=None, secrets=None):
        self.memory = memory
        self.settings = settings
        self.secrets = secrets
        self.vars: dict[str, ToolResult] = {}

    # ── run variables ─────────────────────────────────────────────────────────
    def store(self, step_id: str, output_var: str, result: ToolResult) -> None:
        self.vars[step_id] = result
        if output_var and output_var != step_id:
            self.vars[output_var] = result
        log.debug(
            "context.store step_id=%r output_var=%r result=%r vars=%r",
            step_id,
            output_var,
            result,
            list(self.vars.keys()),
        )

    def resolve_ref(self, var: str, field: str) -> Any:
        res = self.vars.get(var)
        if res is None:
            log.debug("context.resolve_ref var=%r field=%r result=None output=None", var, field)
            return None
        out = res.field_get(field)
        log.debug(
            "context.resolve_ref var=%r field=%r result=%r output=%r",
            var,
            field,
            res,
            out,
        )
        return out

    def has(self, var: str) -> bool:
        return var in self.vars

    # ── preferences / favourites ──────────────────────────────────────────────
    def preference(self, key: str, default: str = "") -> str:
        """Look up a user favourite/preference from memory (best-effort)."""
        if not self.memory:
            return default
        for getter in ("get_favourite", "get_preference"):
            fn = getattr(self.memory, getter, None)
            if callable(fn):
                try:
                    val = fn(key)
                    if val:
                        return val
                except Exception:  # noqa: BLE001
                    pass
        return default

    def prefs_blob(self, query: str) -> str:
        """A short text blob of relevant prefs/memories to feed the planner."""
        if not self.memory:
            return ""
        chunks: list[str] = []
        recall = getattr(self.memory, "recall_summary", None)
        if callable(recall):
            try:
                s = recall(query)
                if s:
                    chunks.append(str(s))
            except Exception:  # noqa: BLE001
                pass
        all_fav = getattr(self.memory, "all_favourites", None)
        if callable(all_fav):
            try:
                favs = all_fav()
                if favs:
                    chunks.append(
                        "Known preferences: "
                        + ", ".join(f"{k}={v}" for k, v in favs.items())
                    )
            except Exception:  # noqa: BLE001
                pass
        return "\n".join(chunks)

    # ── saved / recurring workflows ───────────────────────────────────────────
    def match_saved_workflow(self, normalized_utterance: str) -> Plan | None:
        """Return a previously saved workflow whose trigger matches, else None."""
        if not self.memory:
            return None
        recall = getattr(self.memory, "recall_summary", None)
        if not callable(recall):
            return None
        try:
            blob = recall(f"{_WORKFLOW_TAG} {normalized_utterance}")
        except Exception:  # noqa: BLE001
            return None
        if not blob or _WORKFLOW_TAG not in str(blob):
            return None
        # Extract the JSON payload of the best-matching saved workflow.
        text = str(blob)
        start = text.find(_WORKFLOW_TAG)
        snippet = text[start + len(_WORKFLOW_TAG):]
        try:
            brace = snippet.find("{")
            end = snippet.rfind("}")
            if brace == -1 or end == -1:
                return None
            payload = json.loads(snippet[brace : end + 1])
        except Exception:  # noqa: BLE001
            return None
        trigger = (payload.get("trigger") or "").lower()
        if trigger and trigger not in normalized_utterance.lower() \
                and normalized_utterance.lower() not in trigger:
            return None
        plan = Plan.from_dict(payload.get("plan") or {})
        plan.source = "saved-workflow"
        return plan if plan.steps else None

    def remember_workflow(self, trigger: str, plan: Plan) -> None:
        """Persist a successful plan so it can be replayed by name."""
        if not self.memory:
            return
        pin = getattr(self.memory, "pin_memory", None)
        if not callable(pin):
            return
        payload = {"trigger": trigger.lower(), "plan": plan.to_dict()}
        try:
            pin(f"{_WORKFLOW_TAG} {json.dumps(payload, ensure_ascii=False)}")
            log.info("saved workflow for trigger %r (%d steps)", trigger, len(plan.steps))
        except Exception as e:  # noqa: BLE001
            log.warning("could not save workflow: %s", e)
