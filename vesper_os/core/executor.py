"""PlanExecutor — runs a :class:`Plan` DAG and produces the spoken reply.

Execution model:
  * Topologically order steps by ``depends_on`` *plus* any dependencies implied
    by ``${stepN.field}`` references in their args.
  * Before each step, substitute references against results stored so far.
  * Run the tool via the :class:`MCPManager`, applying the step's ``on_error``
    policy (retry with backoff / skip / abort).
  * After the plan, render ``speak_template`` (which can also reference outputs)
    into the final natural-language response.

The executor never raises into the voice loop — any failure becomes a spoken
apology so VESPER stays responsive.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from .connector import ToolResult
from .types import Plan, PlanStep, REF_RE

log = logging.getLogger("vesper_os.executor")

_MAX_RETRIES = 2
_BACKOFF_BASE = 0.6


class PlanExecutor:
    def __init__(self, manager, tts=None, memory=None):
        self.manager = manager
        self.tts = tts
        self.memory = memory

    # ── public ────────────────────────────────────────────────────────────────
    def run(self, plan: Plan, ctx, *, dry_run: bool = False,
            on_step=None) -> str:
        if plan.clarify and not plan.steps:
            return plan.clarify

        order = self._topo_order(plan)
        aborted = False
        for step in order:
            if aborted:
                break
            if not self._deps_satisfied(step, plan, ctx):
                log.info("skipping %s: upstream dependency failed", step.id)
                ctx.store(step.id, step.output_var,
                          ToolResult.fail("skipped: dependency failed"))
                continue

            args = self._resolve(step.args, ctx)
            log.debug("executor selected tool=%r args=%r", step.tool, args)
            result = self._exec_with_policy(step, args, dry_run)
            log.debug(
                "executor result tool=%r result=%r value=%r summary=%r",
                step.tool,
                result,
                result.value,
                result.summary,
            )
            ctx.store(step.id, step.output_var, result)
            if on_step:
                try:
                    on_step(step, result)
                except Exception:  # noqa: BLE001
                    pass

            if not result.ok and step.on_error == "abort":
                aborted = True
                log.warning("aborting plan at %s: %s", step.id, result.error)

        return self._render_reply(plan, ctx, aborted)

    # ── ordering ──────────────────────────────────────────────────────────────
    def _topo_order(self, plan: Plan) -> list[PlanStep]:
        by_id = {s.id: s for s in plan.steps}
        var_to_id = {s.output_var: s.id for s in plan.steps}
        var_to_id.update({s.id: s.id for s in plan.steps})

        deps: dict[str, set[str]] = {}
        for s in plan.steps:
            d = set(s.depends_on)
            d |= {var_to_id.get(r, r) for r in s.referenced_steps()}
            deps[s.id] = {x for x in d if x in by_id}

        ordered: list[PlanStep] = []
        done: set[str] = set()
        # Stable Kahn: preserve the planner's authored order among ready steps.
        while len(ordered) < len(plan.steps):
            progressed = False
            for s in plan.steps:
                if s.id in done:
                    continue
                if deps[s.id] <= done:
                    ordered.append(s)
                    done.add(s.id)
                    progressed = True
            if not progressed:
                # Cycle / dangling dep — append the rest in authored order.
                for s in plan.steps:
                    if s.id not in done:
                        ordered.append(s)
                        done.add(s.id)
                break
        return ordered

    def _deps_satisfied(self, step: PlanStep, plan: Plan, ctx) -> bool:
        var_to_id = {s.output_var: s.id for s in plan.steps}
        for dep in step.depends_on:
            res = ctx.vars.get(dep) or ctx.vars.get(var_to_id.get(dep, dep))
            if res is not None and not res.ok:
                return False
        return True

    # ── reference substitution ────────────────────────────────────────────────
    def _resolve(self, value: Any, ctx) -> Any:
        if isinstance(value, str):
            return self._resolve_str(value, ctx)
        if isinstance(value, dict):
            return {k: self._resolve(v, ctx) for k, v in value.items()}
        if isinstance(value, list):
            return [self._resolve(v, ctx) for v in value]
        return value

    def _resolve_str(self, s: str, ctx) -> Any:
        # Whole-string single reference → return the native object (not str).
        m = REF_RE.fullmatch(s.strip())
        if m:
            val = ctx.resolve_ref(m.group(1), m.group(2))
            return val if val is not None else ""

        def repl(match: "re.Match") -> str:
            val = ctx.resolve_ref(match.group(1), match.group(2))
            return "" if val is None else str(val)

        return REF_RE.sub(repl, s)

    # ── execution policy ──────────────────────────────────────────────────────
    def _exec_with_policy(self, step: PlanStep, args: dict, dry_run: bool) -> ToolResult:
        retries = _MAX_RETRIES if step.on_error == "retry" else 0
        last: ToolResult = ToolResult.fail("not executed")
        for attempt in range(retries + 1):
            try:
                last = self.manager.execute(step.tool, args, dry_run=dry_run)
            except Exception as e:  # noqa: BLE001
                last = ToolResult.fail(f"{step.tool} error: {e}")
            if last.ok:
                if attempt:
                    log.info("%s succeeded on retry %d", step.tool, attempt)
                return last
            if attempt < retries:
                time.sleep(_BACKOFF_BASE * (attempt + 1))
        return last

    # ── reply rendering ───────────────────────────────────────────────────────
    def _render_reply(self, plan: Plan, ctx, aborted: bool) -> str:
        final_value = self._final_tool_value(plan, ctx)
        if plan.speak_template:
            reply = self._resolve_str(plan.speak_template, ctx)
            reply = reply if isinstance(reply, str) else str(reply)
            reply = reply.strip()
            if reply:
                if not REF_RE.search(plan.speak_template) and final_value:
                    final_text = str(final_value).strip()
                    if final_text and final_text not in reply:
                        reply = f"{reply}\n\n{final_text}"
                if aborted:
                    reply += " (Some steps didn't complete, Sir.)"
                return reply
        # No template — synthesize from the last successful step.
        for step in reversed(plan.steps):
            res = ctx.vars.get(step.id)
            if res and res.ok and (res.summary or res.value):
                return str(res.summary or res.value)
        # Everything failed.
        for step in reversed(plan.steps):
            res = ctx.vars.get(step.id)
            if res and res.error:
                return f"I couldn't finish that, Sir: {res.error}"
        return "Done, Sir."

    def _final_tool_value(self, plan: Plan, ctx) -> Any:
        """Return the last successful primary value before reply rendering."""
        for step in reversed(plan.steps):
            res = ctx.vars.get(step.id) or ctx.vars.get(step.output_var)
            if res and res.ok and res.value is not None:
                log.debug(
                    "executor final tool value step=%r value=%r summary=%r",
                    step.id,
                    res.value,
                    res.summary,
                )
                return res.value
        return None
