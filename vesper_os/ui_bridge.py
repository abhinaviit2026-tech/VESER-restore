"""
VesperUIBridge — live state broadcast + typed-command channel for the browser UI.

Runs a tiny asyncio WebSocket server on ws://localhost:8765 inside its own
daemon thread so it never blocks the main Vesper loop.

Server → client (JSON, ~25 fps state broadcast):
  { "type": "state",
    "state": "booting" | "wake" | "idle" | "listening" | "thinking" | "speaking",
    "amplitude": 0.0 .. 1.0,
    "status": "Loading voice…" }     # human string, "" when none

Client → server (typed command from the browser chat):
  { "type": "command", "id": "<uuid>", "text": "open youtube" }

Server → client (correlated reply to a typed command):
  { "type": "reply", "id": "<uuid>", "text": "Opening YouTube, Sir.", "ok": true }

The browser Orb reacts:
  booting   → loading screen (Kokoro loading / startup suite)
  wake      → waiting-for-wake-word indicator, resting orb
  idle      → normal resting orb
  listening → subtle pulse (waiting for command)
  thinking  → forceHoverState=true (the swirl/hover effect on the Orb, NOT rings)
  speaking  → amplitude drives a CSS scale breathe synced to Kokoro audio
"""
from __future__ import annotations

import asyncio
import json
import threading
import time


class UIBridge:
    """Live state broadcast + typed-command channel for the browser UI.

    New in this revision: :meth:`broadcast` and :attr:`animator` for the
    automation-animation event system.
    """

    PORT = 8765
    TICK = 0.04           # 25 fps broadcast
    AMP_SCALE = 2.5       # RMS ~0..0.4 → visual 0..1

    def __init__(self):
        self._tts = None               # set by vesper after TTSEngine init
        self._voice_state_ref = None   # callable → current voice state string
        self._phase_ref = None         # callable → 'booting'|'wake'|'session'
        self._status_ref = None        # callable → human status string
        self._submit_fn = None         # callable(req_id, text) → enqueue typed cmd
        self._clients: set = set()
        self._pending: dict = {}       # req_id → ws awaiting a reply (loop thread only)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._last_msg = ""
        self._animator = None          # lazy-created AutomationAnimator

    def attach(self, tts, voice_state_fn, phase_fn=None, status_fn=None, submit_fn=None):
        """Called by vesper.__init__ after TTS and state machine are ready.
        phase_fn/status_fn expose the booting/wake loading states; submit_fn
        receives typed commands from the browser chat (routed into vesper)."""
        self._tts = tts
        self._voice_state_ref = voice_state_fn
        self._phase_ref = phase_fn
        self._status_ref = status_fn
        self._submit_fn = submit_fn

    def start(self):
        """Spawn the asyncio server on a daemon thread. Call once at startup."""
        t = threading.Thread(target=self._run, daemon=True, name="vesper-ui-bridge")
        t.start()

    # ── broadcast (thread-safe, any payload) ─────────────────────────────────────
    def broadcast(self, payload: dict) -> None:
        """Thread-safe broadcast of an arbitrary JSON payload to all connected
        WebSocket clients.  Used by :class:`AutomationAnimator` and anything
        else that needs to push data to the React UI."""
        loop = self._loop
        if loop is None:
            return
        try:
            asyncio.run_coroutine_threadsafe(
                self._broadcast_async(payload), loop)
        except Exception:  # noqa: BLE001
            pass

    async def _broadcast_async(self, payload: dict) -> None:
        msg = json.dumps(payload)
        dead: set = set()
        for ws in list(self._clients):
            try:
                await ws.send(msg)
            except Exception:  # noqa: BLE001
                dead.add(ws)
        self._clients -= dead

    # ── animator (lazy property) ──────────────────────────────────────────────
    @property
    def animator(self):
        """Return a shared :class:`AutomationAnimator` wired to :meth:`broadcast`.

        Created lazily so the import only happens when animation is used."""
        if self._animator is None:
            from vesper_os.core.automation_animation import AutomationAnimator
            self._animator = AutomationAnimator(self.broadcast)
        return self._animator

    # ── reply delivery (called from vesper's worker thread) ─────────────────────
    def deliver_reply(self, req_id: str, text: str, ok: bool = True):
        """Thread-safe hand-off from vesper's text-turn worker back into the
        asyncio loop. Schedules the reply send on the event loop thread."""
        loop = self._loop
        if loop is None:
            return
        try:
            asyncio.run_coroutine_threadsafe(
                self._send_reply(req_id, text, ok), loop)
        except Exception:
            pass

    async def _send_reply(self, req_id: str, text: str, ok: bool):
        ws = self._pending.pop(req_id, None)
        if ws is None:
            return
        try:
            await ws.send(json.dumps(
                {"type": "reply", "id": req_id, "text": text, "ok": ok}))
        except Exception:
            pass

    # ── internal ──────────────────────────────────────────────────────────────
    def _run(self):
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._serve())
        except OSError as exc:
            # launch.bat may already have vesper_bridge.py owning port 8765.
            # The standalone monolith should keep running without dumping a
            # daemon-thread traceback when that shared UI port is occupied.
            if getattr(exc, "winerror", None) == 10048 or getattr(exc, "errno", None) in {48, 98, 10048}:
                print(f"[ui_bridge] Port {self.PORT} is already in use; using the existing VESPER bridge.")
            else:
                print(f"[ui_bridge] WebSocket server failed: {exc}")
        finally:
            self._loop = None
            loop.close()

    async def _serve(self):
        try:
            import websockets
        except ImportError:
            print("[ui_bridge] 'websockets' not installed — UI bridge disabled.")
            return

        print(f"[ui_bridge] WebSocket server on ws://localhost:{self.PORT}")
        async with websockets.serve(self._handler, "localhost", self.PORT,
                                    ping_interval=20, ping_timeout=10):
            # Broadcast loop — runs forever alongside the server.
            while True:
                await asyncio.sleep(self.TICK)
                if self._clients:
                    msg = self._build_msg()
                    if msg != self._last_msg:   # skip duplicate frames
                        self._last_msg = msg
                        dead = set()
                        for ws in list(self._clients):
                            try:
                                await ws.send(msg)
                            except Exception:
                                dead.add(ws)
                        self._clients -= dead

    async def _handler(self, ws):
        self._clients.add(ws)
        try:
            # Send current state immediately on connect (so the Orb resyncs).
            await ws.send(self._build_msg())
            async for raw in ws:
                self._on_message(ws, raw)
        except Exception:
            pass
        finally:
            self._clients.discard(ws)
            # Drop any pending replies bound to this socket.
            for rid in [k for k, v in self._pending.items() if v is ws]:
                self._pending.pop(rid, None)

    def _on_message(self, ws, raw):
        """Handle an inbound client message (runs on the loop thread)."""
        try:
            data = json.loads(raw)
        except Exception:
            return
        if not isinstance(data, dict):
            return
        if data.get("type") == "command":
            req_id = str(data.get("id") or "")
            text = (data.get("text") or "").strip()
            if not req_id or not text:
                return
            if self._submit_fn is None:
                # No backend wired — reply gracefully instead of hanging.
                asyncio.ensure_future(self._send_now(ws, {
                    "type": "reply", "id": req_id,
                    "text": "Voice engine isn't ready yet, Sir.", "ok": False}))
                return
            self._pending[req_id] = ws
            try:
                self._submit_fn(req_id, text)
            except Exception:
                self._pending.pop(req_id, None)

    async def _send_now(self, ws, payload: dict):
        try:
            await ws.send(json.dumps(payload))
        except Exception:
            pass

    def _build_msg(self) -> str:
        state = "idle"
        amplitude = 0.0
        status = ""

        phase = self._phase_ref() if self._phase_ref is not None else None
        if self._status_ref is not None:
            status = self._status_ref() or ""

        # Precedence: booting → speaking → thinking/listening → wake → idle.
        if phase == "booting":
            state = "booting"
        else:
            if self._tts is not None and self._tts.is_speaking():
                state = "speaking"
                raw_rms = getattr(self._tts, "_out_rms", 0.0)
                amplitude = min(1.0, float(raw_rms) * self.AMP_SCALE)

            if self._voice_state_ref is not None:
                vs = self._voice_state_ref()
                if vs == "PROCESSING":
                    state = "thinking"
                    amplitude = 0.0
                elif vs == "LISTENING":
                    if state != "speaking":   # speaking wins
                        state = "listening"

            if state == "idle" and phase == "wake":
                state = "wake"

        return json.dumps({
            "type": "state",
            "state": state,
            "amplitude": round(amplitude, 3),
            "status": status,
        })


# Singleton used by vesper.py
bridge = UIBridge()
