"""Langfuse-based observability and tracing for VESPER OS.

This module provides :class:`VesperTracer`, which records every planning step,
tool execution, error, and final reply as structured traces in `Langfuse
<https://langfuse.com>`_.  Traces enable post-hoc debugging, latency analysis,
cost tracking, and quality evaluation.

Fallback Strategy
=================
If ``langfuse`` is not installed **or** the required environment variables
(``LANGFUSE_PUBLIC_KEY``, ``LANGFUSE_SECRET_KEY``) are not set, **every method
silently no-ops**.  This means tracing can be turned on by simply installing the
package and exporting the keys — zero code changes required.

Thread Safety
=============
All public methods acquire a ``threading.Lock`` before touching the Langfuse
client, making concurrent use from the voice loop, background tasks, and API
handlers safe.

Usage
-----
>>> from vesper_os.core.tracing import VesperTracer
>>> tracer = VesperTracer()
>>> tid = tracer.trace_plan("find latest news", plan)
>>> tracer.trace_step(tid, step, "web.search", {"query": "AI news"}, result, 320)
>>> tracer.trace_reply(tid, "Here are the headlines, Sir.", 1200)
>>> tracer.flush()

Dependencies
------------
*   Required: none beyond the standard library.
*   Optional: ``langfuse`` (pip install langfuse).

Environment Variables
---------------------
*   ``LANGFUSE_PUBLIC_KEY`` — Langfuse public key.
*   ``LANGFUSE_SECRET_KEY`` — Langfuse secret key.
*   ``LANGFUSE_HOST`` — Langfuse server URL (default: ``https://cloud.langfuse.com``).
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from typing import Any, Dict, Optional

log = logging.getLogger("vesper_os.tracing")

# ---------------------------------------------------------------------------
# Attempt to import the Langfuse SDK
# ---------------------------------------------------------------------------
_LANGFUSE_AVAILABLE = False
try:
    from langfuse import Langfuse  # type: ignore[import-untyped]
    _LANGFUSE_AVAILABLE = True
    log.debug("langfuse SDK detected")
except ImportError:
    log.info(
        "langfuse is not installed; VesperTracer will operate in no-op mode"
    )


# ---------------------------------------------------------------------------
# VesperTracer
# ---------------------------------------------------------------------------
class VesperTracer:
    """Observability layer that records VESPER operations to Langfuse.

    Parameters
    ----------
    enabled : bool
        Master switch — when ``False`` all methods no-op regardless of whether
        the Langfuse SDK and keys are available.

    Notes
    -----
    The tracer creates one **trace** per user utterance (via :meth:`trace_plan`)
    and attaches **spans** / **generations** for each tool execution step and the
    final reply.  Token-usage / cost fields are populated when the data is
    available (stub-ready for future LLM billing integration).
    """

    def __init__(self, *, enabled: bool = True) -> None:
        self._lock = threading.Lock()
        self._enabled = enabled
        self._client: Any | None = None

        # Maps trace_id -> Langfuse trace object (for attaching child spans)
        self._traces: Dict[str, Any] = {}

        if not self._enabled:
            log.debug("VesperTracer disabled by caller")
            return

        if not _LANGFUSE_AVAILABLE:
            log.debug("VesperTracer: langfuse not installed — no-op mode")
            return

        public_key = os.environ.get("LANGFUSE_PUBLIC_KEY", "")
        secret_key = os.environ.get("LANGFUSE_SECRET_KEY", "")

        if not public_key or not secret_key:
            log.info(
                "LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY not set; "
                "VesperTracer will no-op"
            )
            return

        host = os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com")
        try:
            self._client = Langfuse(
                public_key=public_key,
                secret_key=secret_key,
                host=host,
            )
            log.info("Langfuse client initialised (host=%s)", host)
        except Exception as exc:  # noqa: BLE001
            log.warning("Failed to initialise Langfuse client: %s", exc)
            self._client = None

    # ------------------------------------------------------------------
    # Property helpers
    # ------------------------------------------------------------------
    @property
    def active(self) -> bool:
        """Return ``True`` when the tracer has a live Langfuse client."""
        return self._client is not None

    # ------------------------------------------------------------------
    # Trace: planning step
    # ------------------------------------------------------------------
    def trace_plan(
        self,
        utterance: str,
        plan: Any,
        *,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Create a new trace for a user utterance and its plan.

        Parameters
        ----------
        utterance : str
            The raw user command.
        plan : Plan
            The plan object returned by the Planner.
        user_id : str, optional
            Langfuse user identifier (for multi-user deployments).
        session_id : str, optional
            Langfuse session identifier (groups related traces).
        metadata : dict, optional
            Extra metadata to attach.

        Returns
        -------
        str
            A unique ``trace_id`` to associate subsequent steps and the reply.
        """
        trace_id = uuid.uuid4().hex

        if not self._client:
            return trace_id

        plan_dict: dict = {}
        try:
            plan_dict = plan.to_dict() if hasattr(plan, "to_dict") else {"raw": str(plan)}
        except Exception:  # noqa: BLE001
            plan_dict = {"raw": str(plan)}

        with self._lock:
            try:
                trace = self._client.trace(
                    id=trace_id,
                    name="vesper_command",
                    input={"utterance": utterance},
                    metadata={
                        **(metadata or {}),
                        "plan_source": plan_dict.get("source", "unknown"),
                        "plan_steps": len(plan_dict.get("steps", [])),
                    },
                    user_id=user_id,
                    session_id=session_id,
                )
                self._traces[trace_id] = trace

                # Log the planning phase as a span
                trace.span(
                    name="planner",
                    input={"utterance": utterance},
                    output=plan_dict,
                    metadata={"step_count": len(plan_dict.get("steps", []))},
                )
                log.debug("trace_plan: created trace %s", trace_id)
            except Exception as exc:  # noqa: BLE001
                log.warning("trace_plan failed: %s", exc)

        return trace_id

    # ------------------------------------------------------------------
    # Trace: individual tool execution step
    # ------------------------------------------------------------------
    def trace_step(
        self,
        trace_id: str,
        step: Any,
        tool_name: str,
        args: Dict[str, Any],
        result: Any,
        duration_ms: float,
        *,
        token_usage: Optional[Dict[str, int]] = None,
    ) -> None:
        """Log an individual tool execution within an existing trace.

        Parameters
        ----------
        trace_id : str
            The trace ID returned by :meth:`trace_plan`.
        step : PlanStep or similar
            The plan step being executed.
        tool_name : str
            The name of the tool that was invoked.
        args : dict
            Arguments passed to the tool.
        result : ToolResult or similar
            The result returned by the tool.
        duration_ms : float
            Wall-clock time in milliseconds.
        token_usage : dict, optional
            Token counts (``prompt_tokens``, ``completion_tokens``,
            ``total_tokens``).  Populated when the step involves an LLM call.
        """
        if not self._client:
            return

        result_dict: dict = {}
        try:
            if hasattr(result, "__dict__"):
                result_dict = {
                    "ok": getattr(result, "ok", None),
                    "value": str(getattr(result, "value", "")),
                    "summary": str(getattr(result, "summary", "")),
                    "error": str(getattr(result, "error", "")),
                }
            else:
                result_dict = {"raw": str(result)}
        except Exception:  # noqa: BLE001
            result_dict = {"raw": str(result)}

        step_id = getattr(step, "id", str(step)) if step else "unknown"

        with self._lock:
            trace = self._traces.get(trace_id)
            if trace is None:
                log.debug("trace_step: unknown trace_id %s", trace_id)
                return
            try:
                span_kwargs: dict[str, Any] = {
                    "name": f"tool:{tool_name}",
                    "input": {"step_id": step_id, "args": _safe_serialize(args)},
                    "output": result_dict,
                    "metadata": {
                        "duration_ms": duration_ms,
                        "tool": tool_name,
                    },
                }
                # Attach token usage / cost stub
                if token_usage:
                    span_kwargs["metadata"]["token_usage"] = token_usage
                    span_kwargs["metadata"]["estimated_cost_usd"] = (
                        _estimate_cost(token_usage)
                    )

                trace.span(**span_kwargs)
                log.debug(
                    "trace_step: tool=%s step=%s duration=%dms",
                    tool_name,
                    step_id,
                    duration_ms,
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("trace_step failed: %s", exc)

    # ------------------------------------------------------------------
    # Trace: error
    # ------------------------------------------------------------------
    def trace_error(
        self,
        trace_id: str,
        step: Any,
        error: Exception | str,
    ) -> None:
        """Log a failure during plan execution.

        Parameters
        ----------
        trace_id : str
            The trace ID returned by :meth:`trace_plan`.
        step : PlanStep or similar
            The step that failed.
        error : Exception or str
            The error that occurred.
        """
        if not self._client:
            return

        step_id = getattr(step, "id", str(step)) if step else "unknown"
        error_str = str(error)

        with self._lock:
            trace = self._traces.get(trace_id)
            if trace is None:
                return
            try:
                trace.span(
                    name=f"error:{step_id}",
                    input={"step_id": step_id},
                    output={"error": error_str},
                    level="ERROR",
                    metadata={"error_type": type(error).__name__ if isinstance(error, Exception) else "str"},
                )
                log.debug("trace_error: step=%s error=%s", step_id, error_str[:120])
            except Exception as exc:  # noqa: BLE001
                log.warning("trace_error failed: %s", exc)

    # ------------------------------------------------------------------
    # Trace: final reply
    # ------------------------------------------------------------------
    def trace_reply(
        self,
        trace_id: str,
        reply: str,
        total_duration_ms: float,
        *,
        token_usage: Optional[Dict[str, int]] = None,
    ) -> None:
        """Log the final spoken reply and close the trace.

        Parameters
        ----------
        trace_id : str
            The trace ID returned by :meth:`trace_plan`.
        reply : str
            The final reply string sent to TTS / UI.
        total_duration_ms : float
            Total wall-clock time for the entire command.
        token_usage : dict, optional
            Aggregate token usage for the full pipeline.
        """
        if not self._client:
            return

        with self._lock:
            trace = self._traces.get(trace_id)
            if trace is None:
                return
            try:
                meta: dict[str, Any] = {
                    "total_duration_ms": total_duration_ms,
                }
                if token_usage:
                    meta["token_usage"] = token_usage
                    meta["estimated_cost_usd"] = _estimate_cost(token_usage)

                trace.span(
                    name="reply",
                    output={"reply": reply},
                    metadata=meta,
                )

                # Update the trace-level output
                trace.update(
                    output={"reply": reply},
                    metadata=meta,
                )

                log.debug(
                    "trace_reply: trace=%s total_ms=%d reply_len=%d",
                    trace_id,
                    total_duration_ms,
                    len(reply),
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("trace_reply failed: %s", exc)
            finally:
                # Housekeeping: remove from active traces
                self._traces.pop(trace_id, None)

    # ------------------------------------------------------------------
    # Flush
    # ------------------------------------------------------------------
    def flush(self) -> None:
        """Flush any pending traces to the Langfuse backend.

        Call this before process exit or at the end of a request cycle to
        ensure no data is lost.
        """
        if not self._client:
            return
        with self._lock:
            try:
                self._client.flush()
                log.debug("Langfuse flush complete")
            except Exception as exc:  # noqa: BLE001
                log.warning("Langfuse flush failed: %s", exc)

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------
    def shutdown(self) -> None:
        """Flush and release resources."""
        self.flush()
        with self._lock:
            self._traces.clear()
            if self._client is not None:
                try:
                    self._client.shutdown()
                except Exception:  # noqa: BLE001
                    pass
                self._client = None
        log.debug("VesperTracer shut down")

    # ------------------------------------------------------------------
    # Dunder
    # ------------------------------------------------------------------
    def __repr__(self) -> str:
        status = "active" if self.active else "no-op"
        return f"<VesperTracer status={status} pending_traces={len(self._traces)}>"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _safe_serialize(obj: Any) -> Any:
    """Best-effort conversion of an object to JSON-safe primitives."""
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, dict):
        return {str(k): _safe_serialize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_safe_serialize(v) for v in obj]
    return str(obj)


def _estimate_cost(token_usage: Dict[str, int]) -> float:
    """Rough cost estimate stub — uses generic per-token pricing.

    This is a placeholder.  Real pricing should be looked up from a
    model-specific rate card.  The numbers below approximate Gemini 1.5 Pro
    input/output pricing (USD per 1 M tokens).

    Returns
    -------
    float
        Estimated cost in USD (very approximate).
    """
    INPUT_COST_PER_M = 3.50   # USD per 1M input tokens (placeholder)
    OUTPUT_COST_PER_M = 10.50  # USD per 1M output tokens (placeholder)

    prompt_tokens = token_usage.get("prompt_tokens", 0)
    completion_tokens = token_usage.get("completion_tokens", 0)

    cost = (
        (prompt_tokens / 1_000_000) * INPUT_COST_PER_M
        + (completion_tokens / 1_000_000) * OUTPUT_COST_PER_M
    )
    return round(cost, 6)
