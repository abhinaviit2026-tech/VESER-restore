"""LangGraph-based orchestrator — a gradual replacement for planner.py + executor.py.

Migration Strategy
==================
VESPER OS originally runs a two-phase pipeline:

    1. ``Planner.plan(utterance, ctx) -> Plan``
    2. ``PlanExecutor.run(plan, ctx)   -> str``

This module wraps those same objects as **LangGraph nodes** inside a single
``VesperGraph.run(utterance, ctx) -> str`` call, keeping full backward
compatibility:

*   If ``langgraph`` is installed the request flows through a proper state-machine
    graph (plan → execute → optional retry).
*   If ``langgraph`` is *not* installed, the same ``run()`` method falls back to
    the classic sequential call, so nothing breaks.

Over time, additional nodes (reflection, memory retrieval, human-in-the-loop
confirmation) can be inserted into the graph without touching the voice loop
or the existing Planner / PlanExecutor code.

Usage
-----
>>> from vesper_os.core.langgraph_orchestrator import VesperGraph
>>> graph = VesperGraph(planner=planner, executor=executor)
>>> reply = graph.run("Find the latest AI news and summarise it", ctx)

The returned ``reply`` is the same string the voice loop would have produced
with the old pipeline.

Dependencies
------------
*   Required: ``vesper_os.core.{types, context, planner, executor}``
*   Optional: ``langgraph`` (pip install langgraph).  When absent the module
    still works — it simply skips graph construction and calls planner+executor
    directly.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from .types import Plan
from .context import ExecutionContext
from .planner import Planner
from .executor import PlanExecutor

log = logging.getLogger("vesper_os.langgraph_orchestrator")

# ---------------------------------------------------------------------------
# Attempt to import LangGraph; set a flag so we can degrade gracefully.
# ---------------------------------------------------------------------------
_LANGGRAPH_AVAILABLE = False
try:
    from langgraph.graph import StateGraph, END  # type: ignore[import-untyped]
    _LANGGRAPH_AVAILABLE = True
    log.debug("langgraph detected — VesperGraph will use state-machine mode")
except ImportError:
    log.info(
        "langgraph is not installed; VesperGraph will use legacy "
        "sequential planner+executor fallback"
    )

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_MAX_RETRIES: int = 2  # plan → execute retries before giving up


# ---------------------------------------------------------------------------
# State schema (used by LangGraph as a TypedDict when available)
# ---------------------------------------------------------------------------
class _GraphState(dict):
    """Minimal state container for the VesperGraph.

    Keys
    ----
    utterance : str
        The original user command / voice transcript.
    plan : Plan | None
        The structured plan produced by the Planner.
    result : str
        The spoken reply string produced by the PlanExecutor.
    context : ExecutionContext
        Thread-local execution context (variables, memory, secrets).
    iteration : int
        Current retry counter (0-based).
    needs_retry : bool
        Whether the execute node decided the result warrants another attempt.
    """

    # Provide sensible defaults so nodes can read missing keys safely.
    _DEFAULTS: dict[str, Any] = {
        "utterance": "",
        "plan": None,
        "result": "",
        "context": None,
        "iteration": 0,
        "needs_retry": False,
    }

    def __missing__(self, key: str) -> Any:
        return self._DEFAULTS.get(key)


# ---------------------------------------------------------------------------
# VesperGraph — public API
# ---------------------------------------------------------------------------
class VesperGraph:
    """Drop-in replacement for the ``planner.plan() + executor.run()`` pattern.

    Parameters
    ----------
    planner : Planner
        The existing VESPER planner instance.
    executor : PlanExecutor
        The existing VESPER plan executor instance.
    max_retries : int, optional
        Maximum number of plan → execute retry loops (default ``2``).
    """

    def __init__(
        self,
        planner: Planner,
        executor: PlanExecutor,
        *,
        max_retries: int = _MAX_RETRIES,
    ) -> None:
        self.planner = planner
        self.executor = executor
        self.max_retries = max_retries

        # Build the LangGraph state-machine if the library is available.
        self._compiled_graph: Any | None = None
        if _LANGGRAPH_AVAILABLE:
            try:
                self._compiled_graph = self._build_graph()
                log.debug("LangGraph compiled successfully")
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "Failed to compile LangGraph (%s); falling back to "
                    "sequential mode",
                    exc,
                )

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------
    def run(self, utterance: str, ctx: ExecutionContext) -> str:
        """Plan and execute *utterance*, returning the spoken reply string.

        This is intentionally **drop-in compatible** with the old pattern::

            plan  = planner.plan(utterance, ctx)
            reply = executor.run(plan, ctx)

        If LangGraph is available the request flows through a state-machine
        with optional retry logic.  Otherwise it falls back to the classic
        two-call sequence.

        Parameters
        ----------
        utterance : str
            The raw user command (voice transcript or text).
        ctx : ExecutionContext
            The execution context carrying memory, secrets, and run variables.

        Returns
        -------
        str
            A natural-language reply suitable for TTS / display.
        """
        if self._compiled_graph is not None:
            return self._run_graph(utterance, ctx)
        return self._run_legacy(utterance, ctx)

    # ------------------------------------------------------------------
    # Legacy (no-langgraph) path
    # ------------------------------------------------------------------
    def _run_legacy(self, utterance: str, ctx: ExecutionContext) -> str:
        """Classic sequential planner → executor call."""
        log.debug("legacy path: planning for %r", utterance)
        try:
            plan = self.planner.plan(utterance, ctx)
        except Exception as exc:  # noqa: BLE001
            log.error("planner raised: %s", exc)
            return "I couldn't plan that, Sir. Could you rephrase?"

        try:
            reply = self.executor.run(plan, ctx)
        except Exception as exc:  # noqa: BLE001
            log.error("executor raised: %s", exc)
            return "Something went wrong while executing, Sir."

        return reply

    # ------------------------------------------------------------------
    # LangGraph path
    # ------------------------------------------------------------------
    def _build_graph(self) -> Any:
        """Construct and compile the LangGraph StateGraph.

        Graph topology::

            START ──► plan_node ──► execute_node ──► (should_retry?)
                         ▲                                  │
                         └──── yes (iteration < max) ───────┘
                                                            │
                                                        no ─┘──► END
        """
        graph = StateGraph(_GraphState)

        # --- nodes --------------------------------------------------------
        graph.add_node("plan_node", self._plan_node)
        graph.add_node("execute_node", self._execute_node)
        graph.add_node("reflect_node", self._reflect_node)

        # --- edges --------------------------------------------------------
        graph.set_entry_point("plan_node")
        graph.add_edge("plan_node", "execute_node")
        graph.add_edge("execute_node", "reflect_node")
        graph.add_conditional_edges(
            "reflect_node",
            self._should_retry,
            {
                "retry": "plan_node",
                "end": END,
            },
        )

        return graph.compile()

    # --- node implementations ---------------------------------------------

    def _plan_node(self, state: _GraphState) -> dict:
        """Call the existing Planner and store the resulting Plan in state."""
        utterance: str = state["utterance"]
        ctx: ExecutionContext = state["context"]
        log.debug("plan_node: iteration=%d utterance=%r", state["iteration"], utterance)
        try:
            plan = self.planner.plan(utterance, ctx)
        except Exception as exc:  # noqa: BLE001
            log.error("plan_node: planner raised %s", exc)
            plan = Plan(
                steps=[],
                speak_template="I couldn't plan that, Sir. Could you rephrase?",
                source="fallback",
            )
        return {"plan": plan}

    def _execute_node(self, state: _GraphState) -> dict:
        """Call the existing PlanExecutor and store the reply string."""
        plan: Optional[Plan] = state["plan"]
        ctx: ExecutionContext = state["context"]
        if plan is None or plan.is_empty():
            result = plan.clarify if (plan and plan.clarify) else (
                "I'm not sure how to handle that, Sir."
            )
            return {"result": result, "needs_retry": False}

        log.debug(
            "execute_node: running %d-step plan (%s)",
            len(plan.steps),
            " → ".join(plan.tool_names()),
        )
        try:
            result = self.executor.run(plan, ctx)
        except Exception as exc:  # noqa: BLE001
            log.error("execute_node: executor raised %s", exc)
            result = "Something went wrong while executing, Sir."
        return {"result": result}

    def _reflect_node(self, state: _GraphState) -> dict:
        """Lightweight reflection: decide whether the result looks satisfactory.

        Current heuristic — flag a retry when the result string contains
        an explicit failure marker *and* we still have retries left.  This is
        intentionally simple; future versions can plug in an LLM-based judge.
        """
        result: str = state.get("result", "") or ""
        iteration: int = state.get("iteration", 0) or 0

        _FAILURE_MARKERS = (
            "couldn't finish",
            "went wrong",
            "couldn't plan",
            "error",
            "failed",
        )
        looks_failed = any(marker in result.lower() for marker in _FAILURE_MARKERS)
        needs_retry = looks_failed and iteration < self.max_retries
        new_iteration = (iteration + 1) if needs_retry else iteration

        if needs_retry:
            log.info(
                "reflect_node: result looks unsatisfactory (iter %d/%d); "
                "scheduling retry",
                iteration,
                self.max_retries,
            )
        return {"needs_retry": needs_retry, "iteration": new_iteration}

    # --- conditional edge -------------------------------------------------

    @staticmethod
    def _should_retry(state: _GraphState) -> str:
        """Return 'retry' or 'end' for the conditional edge after reflect."""
        if state.get("needs_retry", False):
            return "retry"
        return "end"

    # --- runner -----------------------------------------------------------

    def _run_graph(self, utterance: str, ctx: ExecutionContext) -> str:
        """Invoke the compiled LangGraph with the initial state."""
        initial_state = _GraphState(
            utterance=utterance,
            plan=None,
            result="",
            context=ctx,
            iteration=0,
            needs_retry=False,
        )
        try:
            final_state = self._compiled_graph.invoke(initial_state)
            return final_state.get("result", "") or "Done, Sir."
        except Exception as exc:  # noqa: BLE001
            log.error("LangGraph invocation failed (%s); falling back", exc)
            return self._run_legacy(utterance, ctx)
