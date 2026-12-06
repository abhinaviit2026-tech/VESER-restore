"""VesperOS — the orchestrator that wires everything together.

It owns the registry, manager, planner and executor, exposes a single testable
:meth:`handle` entry point (utterance → spoken reply), and a voice-first
:meth:`run` loop that reuses the monolith's wake-word + STT + TTS.

The change vs. the old assistant: where ``vesper.py`` did
``resolve_intent → dispatch`` (one tool), VESPER OS does
``planner.plan → executor.run`` (a chain of tools).
"""

from __future__ import annotations

import logging
import time
import uuid

from .bridge.legacy import LegacyBridge
from .config import SecretStore, Settings
from .core.context import ExecutionContext
from .core.executor import PlanExecutor
from .core.manager import MCPManager
from .core.planner import Planner
from .core.registry import ToolRegistry
from .core.semantic import SemanticLayer

# ── Optional next-gen modules (graceful fallback if not yet installed) ────────
try:
    from .core.langgraph_orchestrator import VesperGraph  # type: ignore[import-untyped]
except ImportError:
    VesperGraph = None  # type: ignore[misc,assignment]

try:
    from .core.vector_memory import QdrantMemory  # type: ignore[import-untyped]
except ImportError:
    QdrantMemory = None  # type: ignore[misc,assignment]

try:
    from .core.tracing import VesperTracer  # type: ignore[import-untyped]
except ImportError:
    VesperTracer = None  # type: ignore[misc,assignment]

try:
    from .core.automation_animation import AutomationAnimator
except ImportError:
    AutomationAnimator = None  # type: ignore[misc,assignment]

log = logging.getLogger("vesper_os.app")


class VesperOS:
    def __init__(self, *, settings: Settings | None = None,
                 prefer_monolith: bool = True, mount_external: bool | None = None):
        self.settings = settings or Settings().load()
        self.bridge = LegacyBridge(prefer_monolith=prefer_monolith, settings=self.settings)
        self.secrets = SecretStore(self.settings)

        self.registry = ToolRegistry(embed_fn=self.bridge.embed)
        self.manager = MCPManager(
            self.registry, settings=self.settings, secrets=self.secrets, bridge=self.bridge
        )
        self.semantic = SemanticLayer(self.bridge.gemini, self.registry)

        # ── Tracing / observability ───────────────────────────────────────────
        self.tracer = None
        if VesperTracer is not None:
            try:
                self.tracer = VesperTracer(
                    enabled=bool(self.settings.get("LANGFUSE_ENABLED", True))
                )
                log.info("VesperTracer initialised")
            except Exception as exc:  # noqa: BLE001
                log.warning("VesperTracer unavailable: %s", exc)

        # ── Automation animation ──────────────────────────────────────────────
        self.animator: AutomationAnimator | None = None
        if AutomationAnimator is not None:
            try:
                # We use a lazy import of the UIBridge singleton so that
                # animation events are broadcast to all connected WebSocket
                # clients automatically.
                from .ui_bridge import bridge as ui_bridge
                self.animator = ui_bridge.animator
                log.info("AutomationAnimator wired to UIBridge")
            except Exception as exc:  # noqa: BLE001
                log.warning("AutomationAnimator unavailable: %s", exc)

        # ── Classic planner + executor (always available as fallback) ──────────
        self.planner = Planner(
            self.bridge.gemini, self.registry, self.semantic, self.bridge.memory,
            shortlist_k=self.settings.get("SHORTLIST_K", 14),
        )
        self.executor = PlanExecutor(self.manager, self.bridge.tts, self.bridge.memory)

        # ── LangGraph orchestrator (replaces planner+executor when ready) ─────
        self.graph = None
        if VesperGraph is not None:
            try:
                self.graph = VesperGraph(
                    planner=self.planner,
                    executor=self.executor,
                )
                log.info("VesperGraph (LangGraph) initialised — will use graph-based execution")
            except Exception as exc:  # noqa: BLE001
                log.warning("VesperGraph unavailable, falling back to planner+executor: %s", exc)

        # Discover + load connectors.
        self.manager.discover(external_file=self.settings.get("EXTERNAL_MCP_FILE"))
        self.manager.load_all(eager_only=True)
        # For routing to work, the registry must know about lazy tools too. We
        # load every discovered connector once (cheap for our connectors; heavy
        # ones guard their own imports) so the planner can see all tools.
        self._load_for_routing()
        if mount_external is None:
            mount_external = bool(self.settings.get("MOUNT_EXTERNAL_MCP"))
        if mount_external:
            self.manager.mount_external()
        self.registry.build_semantic_index()
        log.info("VESPER OS ready: %d tools across %d connectors",
                 len(self.registry), len(self.manager.manifests))

    def _load_for_routing(self) -> None:
        disabled = set(self.settings.get("DISABLED_CONNECTORS", []))
        for name in self.manager.manifests:
            if name in disabled:
                continue
            try:
                self.manager.load(name)
            except Exception as e:  # noqa: BLE001
                log.warning("connector %r unavailable for routing: %s", name, e)

    # ── core entry point ──────────────────────────────────────────────────────
    def handle(self, utterance: str, *, dry_run: bool | None = None,
               on_step=None, remember: bool = True) -> str:
        if dry_run is None:
            dry_run = bool(self.settings.get("DRY_RUN"))
        ctx = ExecutionContext(self.bridge.memory, self.settings, self.secrets)
        try:
            self.bridge.memory.store("user", utterance)
        except Exception:  # noqa: BLE001
            pass

        plan_id = uuid.uuid4().hex[:12]
        t0 = time.perf_counter()

        # ── Tracing: begin trace ──────────────────────────────────────────────
        trace_id = None
        if self.tracer is not None:
            try:
                plan_stub = type("_P", (), {"steps": [], "source": "pending"})()
                trace_id = self.tracer.trace_plan(utterance, plan_stub)
            except Exception:  # noqa: BLE001
                pass

        # ── Plan ──────────────────────────────────────────────────────────────
        plan = self.planner.plan(utterance, ctx)
        if plan.clarify and not plan.steps:
            self._remember_turn(utterance, plan.clarify, remember)
            self._end_trace(trace_id, plan.clarify, t0)
            return plan.clarify

        # ── Animation: plan_started ───────────────────────────────────────────
        if self.animator is not None:
            try:
                step_dicts = [
                    {"step_id": f"{plan_id}-{i}", "tool_name": s.tool}
                    for i, s in enumerate(plan.steps)
                ]
                self.animator.start_plan(plan_id, step_dicts, utterance)
            except Exception:  # noqa: BLE001
                pass

        # ── Execute (with per-step animation hooks) ───────────────────────────
        def _animated_on_step(step, result):
            """Wraps the caller's on_step with animation events."""
            step_id = f"{plan_id}-{getattr(step, 'id', 'x')}"
            dur = (time.perf_counter() - t0) * 1000
            if self.animator is not None:
                try:
                    if result is None:
                        # Step is starting.
                        self.animator.start_step(
                            plan_id, step_id,
                            getattr(step, "tool", "unknown"),
                            getattr(step, "args", {}),
                        )
                    elif getattr(result, "ok", True):
                        self.animator.complete_step(
                            plan_id, step_id,
                            {"value": str(getattr(result, "value", ""))},
                            dur,
                        )
                    else:
                        self.animator.fail_step(
                            plan_id, step_id,
                            str(getattr(result, "error", "unknown error")),
                            dur,
                        )
                except Exception:  # noqa: BLE001
                    pass
            if on_step is not None:
                on_step(step, result)

        reply = self.executor.run(plan, ctx, dry_run=dry_run, on_step=_animated_on_step)

        # ── Animation: plan_completed ─────────────────────────────────────────
        total_ms = (time.perf_counter() - t0) * 1000
        if self.animator is not None:
            try:
                self.animator.complete_plan(plan_id, reply, total_ms)
            except Exception:  # noqa: BLE001
                pass

        self._remember_turn(utterance, reply, remember)
        self._end_trace(trace_id, reply, t0)
        return reply

    def plan_only(self, utterance: str):
        """Return the Plan without executing (for inspection/tests)."""
        ctx = ExecutionContext(self.bridge.memory, self.settings, self.secrets)
        return self.planner.plan(utterance, ctx)

    def _remember_turn(self, utterance: str, reply: str, remember: bool) -> None:
        if not remember:
            return
        try:
            self.bridge.memory.store("assistant", reply)
        except Exception:  # noqa: BLE001
            pass

    def _end_trace(self, trace_id, reply: str, t0: float) -> None:
        """Close a Langfuse trace (if one was opened)."""
        if trace_id is None or self.tracer is None:
            return
        try:
            total_ms = (time.perf_counter() - t0) * 1000
            self.tracer.trace_reply(trace_id, reply, total_ms)
        except Exception:  # noqa: BLE001
            pass

    # ── voice-first loop (requirement #6) ──────────────────────────────────────
    def run(self) -> None:
        greeting = self.settings.get("WAKE_GREETING", "Yes, Sir?")
        self.bridge.speak("VESPER OS online.")
        try:
            while True:
                wake = self.bridge.listen_wake()
                if not wake:
                    break
                self.bridge.speak(greeting)
                cmd = self.bridge.listen()
                if not cmd:
                    continue
                reply = self.handle(cmd)
                self.bridge.speak(reply)
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        try:
            self.manager.shutdown()
        except Exception:  # noqa: BLE001
            pass

    # ── introspection ─────────────────────────────────────────────────────────
    def list_tools(self) -> list[str]:
        return sorted(self.registry.names())

    def health(self) -> dict:
        return self.manager.health()

    def diagnostics(self) -> dict:
        """Subsystem status for `--health`: bridge, gemini, memory, planner,
        executor, and tool/connector counts — with exact failure detail."""
        b = self.bridge
        gemini_real = type(b.gemini).__name__ == "GeminiEngine"
        gemini_ready = bool(getattr(b.gemini, "_ready", gemini_real)) or gemini_real
        memory_real = type(b.memory).__name__ == "MemoryModule"
        monolith = b._vesper_mod is not None

        subsystems = {
            "bridge": (monolith,
                       "monolith vesper.py imported" if monolith
                       else "fallbacks (vesper.py not imported) — see bridge log"),
            "gemini": (gemini_ready,
                       f"{type(b.gemini).__name__} ready" if gemini_ready
                       else "no LLM backend — set GEMINI_API_KEY"),
            "memory": (True,
                       "ChromaDB MemoryModule" if memory_real else "in-memory fallback store"),
            "planner": (True,
                        "LLM-driven" if gemini_ready else "heuristic fallback (no LLM)"),
            "executor": (True, "operational"),
        }
        counts = {
            "connectors": len(self.manager.manifests),
            "loaded_connectors": len(self.manager.loaded),
            "tools": len(self.registry),
        }
        return {"subsystems": subsystems, "counts": counts,
                "connectors": self.manager.health()}


def run() -> None:
    """Module-level convenience entry point."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    VesperOS().run()
