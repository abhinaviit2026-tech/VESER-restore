"""LegacyBridge — adapts the engines inside the monolithic ``vesper.py``.

VESPER OS reuses, rather than reimplements, the tuned pieces that already exist:

* ``GeminiEngine`` — LLM planning + conversational answers + vision.
* ``TTSEngine`` — Kokoro voice output.
* ``MemoryModule`` — ChromaDB long-term memory + favourites + embeddings.
* ``WhatsAppAgent`` / ``InstagramAgent`` / ``BrowserAgent`` — Selenium agents
  that the ``meta`` and ``browser_automation`` connectors wrap.
* ``_listen`` / ``_listen_wake`` — the STT pipeline (Google STT + Whisper).

Everything is loaded **defensively**: importing ``vesper`` pulls in heavy,
optional dependencies (selenium, cv2, mediapipe, kokoro, chromadb…). If any of
that is unavailable, the bridge degrades to lightweight fallbacks so VESPER OS
still runs in text/dry-run mode and in CI:

* a direct ``google.generativeai`` client if a key is present, else a null LLM;
* a print-only TTS;
* an in-memory key/value memory with a hashing-based embedder.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os

log = logging.getLogger("vesper_os.bridge")


class LegacyBridge:
    def __init__(self, *, prefer_monolith: bool = True, settings=None):
        self.settings = settings
        self._vesper_mod = None
        self._vesper = None            # a full vesper() instance, if we build one
        self.gemini = None
        self.tts = None
        self.memory = None
        self.wa = None
        self.instagram = None
        self.browser = None
        self.ctrl = None

        if prefer_monolith:
            self._try_load_monolith()

        # Fill any gaps with fallbacks.
        if self.gemini is None:
            self.gemini = _FallbackGemini()
        if self.tts is None:
            self.tts = _PrintTTS()
        if self.memory is None:
            self.memory = _FallbackMemory()

    # ── monolith loading ──────────────────────────────────────────────────────
    def _try_load_monolith(self) -> None:
        # Make the import robust regardless of the current working directory:
        # vesper.py lives at the project root, which is the parent of the
        # vesper_os package. Put that directory on sys.path[0] so `import vesper`
        # always resolves to the real monolith, never to a stray module.
        import sys
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent.parent  # …/VESER
        vesper_path = root / "vesper.py"
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))

        # vesper.py prints emoji at import time (e.g. "⚙️ Config overlay…").
        # On Windows the console defaults to cp1252, so those writes raise
        # UnicodeEncodeError and abort the whole import — silently dropping us to
        # fallbacks. Force the std streams to UTF-8 (replacing anything the font
        # can't render) so the monolith import survives on any console.
        for _stream in (sys.stdout, sys.stderr):
            reconfigure = getattr(_stream, "reconfigure", None)
            if callable(reconfigure):
                try:
                    reconfigure(encoding="utf-8", errors="replace")
                except (ValueError, OSError):
                    pass
        if not vesper_path.exists():
            log.warning(
                "vesper.py not found at %s — using fallbacks. "
                "Recovery: keep vesper.py at the project root next to the "
                "vesper_os/ package.", vesper_path,
            )
            return
        try:
            import vesper as vmod  # noqa: WPS433 — intentional dynamic import

            self._vesper_mod = vmod
            log.info("imported monolith vesper.py")
        except Exception as e:  # noqa: BLE001
            log.warning(
                "vesper.py present at %s but import failed (%s); using fallbacks. "
                "Recovery: run `python -c \"import vesper\"` from the project root "
                "to see the underlying error (often a missing dependency or a "
                "module-name collision on sys.path).",
                vesper_path, e,
            )
            return

        # Instantiate engines individually so one failure doesn't sink the rest.
        self._build_engines(vmod)

    def _build_engines(self, vmod) -> None:
        # Screen pipeline is a dependency of GeminiEngine in the monolith.
        screen = _safe(lambda: vmod.ScreenCapturePipeline(), "ScreenCapturePipeline")
        self.gemini = _safe(lambda: vmod.GeminiEngine(screen), "GeminiEngine")
        self.tts = _safe(lambda: vmod.TTSEngine(), "TTSEngine")
        self.memory = _safe(lambda: vmod.MemoryModule(), "MemoryModule")
        # Selenium agents are constructed lazily by their connectors (they open
        # browsers); we only keep references to the classes here.
        self._wa_cls = getattr(vmod, "WhatsAppAgent", None)
        self._ig_cls = getattr(vmod, "InstagramAgent", None)
        self._browser_cls = getattr(vmod, "BrowserAgent", None)
        self.ctrl = _safe(lambda: self._make_ctrl(vmod), "SystemController")

    def _make_ctrl(self, vmod):
        """SystemController's signature varies across monolith versions; try the
        richest form first (tts + roaster), then degrade."""
        roaster = _safe(lambda: vmod.ErrorRoaster(), "ErrorRoaster")
        for attempt in (
            lambda: vmod.SystemController(self.tts, roaster),
            lambda: vmod.SystemController(self.tts),
            lambda: vmod.SystemController(),
        ):
            try:
                return attempt()
            except TypeError:
                continue
        return None

    # ── lazy Selenium agents (used by connectors) ─────────────────────────────
    def whatsapp_agent(self):
        if self.wa is None and getattr(self, "_wa_cls", None):
            # WhatsAppAgent now needs the fully initialized brain + TTS. Reuse
            # the monolith-owned instance so contact verification, scheduler and
            # the visible Selenium window all share one durable browser session.
            full = self._ensure_vesper()
            self.wa = getattr(full, "wa", None) if full is not None else None
            if self.wa is None:
                self.wa = _safe(self._make_wa, "WhatsAppAgent")
        return self.wa

    def _make_wa(self):
        # The monolith's WhatsAppAgent signature varies; try common shapes.
        for attempt in (
            lambda: self._wa_cls(getattr(self._ensure_vesper(), "brain", None), self.tts),
            lambda: self._wa_cls(self.tts),
            lambda: self._wa_cls(),
        ):
            try:
                return attempt()
            except TypeError:
                continue
        return None

    def instagram_agent(self):
        if self.instagram is None and getattr(self, "_ig_cls", None):
            self.instagram = _safe(self._make_ig, "InstagramAgent")
        return self.instagram

    def _make_ig(self):
        # The monolith's InstagramAgent needs (tts, roaster). Older shapes took
        # fewer args, so try the richest form first and degrade.
        roaster = None
        if self._vesper_mod is not None:
            roaster = _safe(lambda: self._vesper_mod.ErrorRoaster(), "ErrorRoaster")
        for attempt in (
            lambda: self._ig_cls(self.tts, roaster),
            lambda: self._ig_cls(self.tts),
            lambda: self._ig_cls(),
        ):
            try:
                return attempt()
            except TypeError:
                continue
        return None

    def browser_agent(self):
        if self.browser is None and getattr(self, "_browser_cls", None):
            self.browser = _safe(lambda: self._browser_cls(), "BrowserAgent")
        return self.browser

    # ── embeddings for the registry's semantic index ──────────────────────────
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of texts. Prefer the memory module's embedder; else a
        deterministic hashing embedder (good enough for token-overlap routing)."""
        fn = getattr(self.memory, "embed", None) or getattr(self.memory, "embed_texts", None)
        if callable(fn):
            try:
                vecs = fn(texts)
                if vecs:
                    return list(vecs)
            except Exception as e:  # noqa: BLE001
                log.debug("memory.embed failed, hashing fallback: %s", e)
        return [_hash_embed(t) for t in texts]

    # ── STT proxies (voice loop) ───────────────────────────────────────────────
    def listen_wake(self):
        v = self._ensure_vesper()
        if v and hasattr(v, "_listen_wake"):
            return v._listen_wake()
        return _console_wake()

    def listen(self):
        v = self._ensure_vesper()
        if v and hasattr(v, "_listen"):
            return v._listen()
        return _console_listen()

    def speak(self, text: str) -> None:
        try:
            self.tts.speak(text)
        except Exception:  # noqa: BLE001
            print(f"\n  🤖 VESPER: {text}\n")

    def _ensure_vesper(self):
        """Build a full vesper() instance only if we actually need its STT.

        Constructing it is expensive (opens mics, threads) so we defer until the
        voice loop asks to listen.
        """
        if self._vesper is not None:
            return self._vesper
        if not self._vesper_mod:
            # The WebSocket bridge starts with a lightweight connector core.
            # Import the monolith only for a real legacy-only operation.
            self._try_load_monolith()
        if not self._vesper_mod:
            return None
        self._vesper = _safe(lambda: self._vesper_mod.vesper(), "vesper()")
        return self._vesper


# ── helpers ──────────────────────────────────────────────────────────────────
def _safe(factory, label: str):
    try:
        return factory()
    except Exception as e:  # noqa: BLE001
        log.warning("could not construct %s (%s); skipping", label, e)
        return None


def _hash_embed(text: str, dim: int = 256) -> list[float]:
    """Deterministic bag-of-words hashing embedding — no model required."""
    vec = [0.0] * dim
    for tok in text.lower().split():
        h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
        vec[h % dim] += 1.0
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def _console_wake():
    try:
        input("\n[VESPER OS] press Enter to give a command (Ctrl-C to quit)… ")
        return "console"
    except (EOFError, KeyboardInterrupt):
        return None


def _console_listen():
    try:
        return input("You: ").strip() or None
    except (EOFError, KeyboardInterrupt):
        return None


# ── fallback engines ───────────────────────────────────────────────────────────
class _FallbackGemini:
    """Minimal LLM using google-generativeai directly, or a null responder."""

    def __init__(self):
        self._model = None
        key = os.environ.get("GEMINI_API_KEY") or os.environ.get("VESPER_GEMINI_API_KEY")
        if key:
            try:
                import google.generativeai as genai  # type: ignore

                genai.configure(api_key=key)
                self._model = genai.GenerativeModel(
                    os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
                )
                log.info("fallback Gemini client ready")
            except Exception as e:  # noqa: BLE001
                log.warning("fallback Gemini unavailable: %s", e)

    def quick_answer(self, text: str, context: str = "", tone_prompt: str = "",
                     long: bool = False, max_tokens: int | None = None) -> str | None:
        if not self._model:
            return None
        prompt = "\n\n".join(p for p in (tone_prompt, context, f"User: {text}") if p)
        try:
            resp = self._model.generate_content(
                prompt,
                generation_config={
                    "temperature": 0.4,
                    "max_output_tokens": max_tokens or (2048 if long else 1024),
                },
            )
            return (getattr(resp, "text", "") or "").strip() or None
        except Exception as e:  # noqa: BLE001
            log.warning("fallback Gemini call failed: %s", e)
            return None


class _PrintTTS:
    def speak(self, text: str, blocking: bool = False) -> None:  # noqa: ARG002
        print(f"\n  🤖 VESPER: {text}\n")


class _FallbackMemory:
    """Tiny in-process memory so prefs/workflows have *somewhere* to live."""

    def __init__(self):
        self._favs: dict[str, str] = {}
        self._pins: list[str] = []
        self._turns: list[tuple[str, str]] = []

    def store(self, role: str, text: str) -> None:
        self._turns.append((role, text))

    def recall_summary(self, query: str) -> str:
        q = query.lower()
        hits = [p for p in self._pins if any(w in p.lower() for w in q.split())]
        return "\n".join(hits[-5:])

    def get_favourite(self, category: str) -> str:
        return self._favs.get(category, "")

    def all_favourites(self) -> dict:
        return dict(self._favs)

    def save_favourite(self, category: str, value: str) -> None:
        self._favs[category] = value

    def pin_memory(self, fact: str) -> str:
        self._pins.append(fact)
        return "noted"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [_hash_embed(t) for t in texts]
