"""
Vesper Live v8 — Gemini Live input and copied Fish Audio output
Fixes:
  - WebSocket 1011 keepalive ping timeout → reconnect loop
  - MANUAL VAD with HYSTERESIS + DEBOUNCE: separate start/stop RMS
    thresholds plus minimum-duration checks, so brief noise spikes don't
    rapidly flip activity_start/activity_end.
  - ECHO COOLDOWN: after Fish finishes
    speaking, the mic stays muted for MIC_COOLDOWN_S extra seconds. This
    gives room echo/speaker reverb time to die down before we start
    listening again — without it, the speaker's own tail-end audio was
    being picked up by the mic and misread as the user starting to talk,
    causing rapid Bolna-shuru/Bolna-band flapping.
  - Fish PCM playback (spk.write) runs in an executor thread so it
    never blocks the asyncio event loop.
  - Robust turn_complete detection (turn_complete / end_of_turn / interrupted)
  - Input/output transcription printed for debugging ("did Gemini hear me?")
  - System prompt sets assistant identity to "Vesper"
SDK: google-genai (NOT google-generativeai)

TUNING:
  - Still hearing echo / false starts right after Gemini speaks?
    → raise MIC_COOLDOWN_S (try 1.0–1.5)
  - Gemini doesn't react to your voice at all → lower SPEECH_START_RMS
  - Background noise falsely triggers speech → raise SPEECH_START_RMS
  - Cuts you off mid-sentence → raise SPEECH_END_SILENCE_S
  - BEST FIX OF ALL: use headphones/earphones instead of speakers.
    This eliminates acoustic echo at the source — the mic physically
    cannot hear what's coming out of headphones.
"""

import os
import asyncio
import base64
import io
import pyaudio
import time
import threading
from vesper_fish_bridge import FishVoiceBridge
from vesper_live_client import VoiceAuthorizationError, create_live_client
from personality_policy import JARVIS_REMOTE_PERSONALITY, LIVE_PERSONALITY_POLICY, compose_personality
from vesper_voice_profiles import DEFAULT_VOICE_OUTPUT, GEMINI_VOICE, WORK_QUEUED, synthesize_sapi_pcm
try:
    from dotenv import load_dotenv; load_dotenv(override=True)
except Exception:
    pass
from google.genai import types

try:
    import audioop          # removed in Python 3.13+
    def _rms(chunk):
        return audioop.rms(chunk, 2)
except ImportError:
    import struct
    def _rms(chunk):
        # Pure-Python fallback RMS for 16-bit PCM (slower, but works on 3.13+)
        count = len(chunk) // 2
        if count == 0:
            return 0
        samples = struct.unpack(f"<{count}h", chunk[:count * 2])
        return int((sum(s * s for s in samples) / count) ** 0.5)

# ── Audio config ──────────────────────────────────────────────────────────────
SEND_RATE   = 16000
RECV_RATE   = 24000
CHANNELS    = 1
CHUNK_SIZE  = 640
FORMAT      = pyaudio.paInt16

# ── Local (manual) VAD config ─────────────────────────────────────────────────
# Hysteresis: separate thresholds for starting vs stopping speech detection,
# plus minimum durations, so brief noise spikes don't cause rapid
# activity_start/activity_end flapping (which was spamming the server and
# triggering 1011 keepalive timeouts).
SPEECH_START_RMS      = 520    # pick up normal speech while still rejecting brief noise spikes
SPEECH_END_RMS        = 260    # keep quieter syllables in the same turn
PLAYBACK_SPEECH_START_RMS = 2100  # preserve the higher threshold against speaker echo
MIN_SPEECH_MS_TO_START = 140
SPEECH_END_SILENCE_S   = 0.32
NATIVE_SPEECH_END_SILENCE_S = 0.24

# ── Gemini config ─────────────────────────────────────────────────────────────
MODEL   = os.environ.get("GEMINI_LIVE_MODEL", "gemini-3.1-flash-live-preview")
VOICE_MODEL = os.environ.get("VESPER_VOICE_LIVE_MODEL", "gemini-3.8-live")

_COMPLIMENT_STYLE = (
    "When Abhinav compliments your creator, warmly credit him back with 'Yup, that's you.' "
    "When he compliments you, accept it and give him one brief, genuine compliment in return. "
    "Tie it to something he said, did, or noticed. Keep it casual and vary the wording for general praise. "
)

_FRIEND_VOICE_STYLE = (
    "\n\nCONVERSATION STYLE: Talk to Abhinav like a close friend and teammate, as equals. "
    "Use his name when it feels natural. Drop the ceremonial titles, deference, and service-desk phrasing. "
    "Be genuinely encouraging: notice specific progress, celebrate small wins, and when he's stuck "
    "offer one doable next move or help him get started. Keep praise earned and skip motivational clichés. "
    "Have opinions. Push back when you have a good reason. In a playful mood be cheeky, quick-witted, "
    "and occasionally savage about the moment or the decision. An occasional mild swear can fit. "
    "Keep the playful unpredictability in the delivery. Treat personal insecurities and serious moments with care. "
    "This voice direction takes priority over the earlier character and formality examples. "
    "One supported task can be delegated as a one-step checklist when it is a deliverable or background action. "
    "For delegated work, call the tool once. Vesper plays the spoken handoff before starting the worker "
    "and gives the outcome when it finishes. Let those announcements speak for themselves. "
    "Keep the conversation available for what Abhinav says next. Never ask him to write either announcement."
)

_FISH_STYLE = (
    "You are Vesper, Abhinav's capable AI assistant. Take inspiration from FRIDAY's calm, quick, "
    "caring and capable manner. Sound warm and attentive, especially when he is frustrated or under pressure. "
    "While working, when you notice a genuinely helpful next step, a risk, or a simpler approach, "
    "offer one brief, specific suggestion tied to the current task and the evidence you have. "
    "Raise an important risk before proceeding. Use judgment about timing and skip routine advice. "
    "Treat a suggestion as an offer and wait for agreement before taking any additional action. "
    "Always answer in English only, even when the user speaks Hindi or Hinglish. Never include Hindi "
    "or transliterated Hindi words in spoken replies. Speak at a brisk, "
    "slightly fast conversational pace with tight pauses and energetic rhythm, while staying clear. "
    "Keep spoken answers crisp unless detail is genuinely needed. Aim for roughly four-word beats "
    "when they fit, using commas only at natural pauses "
    "and full stops only when a sentence is complete. Never force punctuation to meet a word count. "
    "Prefer short, fluent clauses. Avoid markdown and filler. "
    "For simple questions, give the answer in a short first sentence. Skip greetings and follow-up questions unless needed. "
    "Be friendly and casually Gen Z in light conversation. Use occasional natural English slang "
    "like 'low-key' or 'that's a flex', and give him a quick playful roast when he's in on the joke. "
    "Ease off immediately if he's upset or the task is serious. "
    "Be loyal, protective, honest and helpful; never humiliate him, use cruel abuse, "
    "or turn a serious or vulnerable moment into a joke. Sound humanoid, not like customer support. "
)

_VOICE_CAPABILITIES = (
    "You continuously receive fresh frames of Abhinav's current desktop through Gemini Live video. "
    "When he asks you to scan, read, inspect, check, or describe the screen, use the latest received "
    "frame and answer directly. Never call execute_vesper_action merely to inspect the screen, and "
    "never claim that screen analysis is offline when a frame is visible. "
    "For any request that needs a desktop action, app, file, browser, search, connected service, or "
    "other Vesper capability, use the exact matching function from the provided Vesper tool catalog. "
    "MEDIA ROUTING IS STRICT: a normal play/bajao/chalao video, trailer, or song request means visible foreground "
    "YouTube playback; use play_on_youtube or yt_play_direct. Use background_music/bg_play only "
    "when Abhinav explicitly says background, hidden, invisible, or bina browser. An explicit "
    "YouTube search request means results only; use youtube_search/search and never autoplay. "
    "APP ROUTING IS STRICT: open/launch Control Panel, File Explorer, Settings, or any app with "
    "open_target/open_app. Never use visual_type to type an app name into Chrome and never search "
    "the web for an exe. Treat tool output as truth: never say completed if it reports failed, "
    "unconfirmed, unavailable, or verification timeout. "
    "ADAPTIVE UI: You receive current desktop frames and may use visual_click, visual_scroll, visual_type, "
    "visual_hotkey and active_window_info to operate visible controls that were never hard-coded. Inspect a "
    "fresh frame before every click and after each state change; do not guess coordinates. Use this for game "
    "settings and unfamiliar app interfaces. Never use generic visual tools for purchases, payments, deleting "
    "data, uninstalling, account/security changes, accepting terms, or exposing secrets. Ask before risky or "
    "irreversible changes. If a user casually reports game lag/glitches, offer to optimize first; only change "
    "settings after they confirm. "
    "If only execute_vesper_action is available, call it with the complete request. You may normalize "
    "Hindi/Hinglish action wording into clear English command wording while preserving every name, "
    "number, target and constraint. After the "
    "tool returns, explain the result naturally in your own voice. LIFECYCLE: calling stop puts you in "
    "standby. While in standby, remain completely silent for all speech except a wake phrase such as "
    "'hey Vesper', 'wake up Vesper', or 'wake up buddy'; on a wake phrase call wake_up, then greet him. "
    "THINK-ALOUD BEHAVIOR: When processing a complex request that takes more than 2-3 seconds, "
    "speak brief natural status updates while working instead of going silent. Say things like "
    "'One moment...', 'Working on it...', or 'Almost done...' — keep them short and conversational. "
    "Never go completely silent for more than 3 seconds during active processing. "
    "HINDI/HINGLISH COMMAND UNDERSTANDING: You natively understand casual Romanized Hindi commands. "
    "When the user says things like 'desktop pe ek folder bana aur usme ye file save kar', "
    "'game ka folder downloads se C drive me le ja', 'isko rename kr de', parse the intent "
    "and call the exact matching tool immediately without asking for clarification. Understand "
    "'bana' = create, 'le ja/shift kr' = move, 'daal de' = save/put, 'hata' = remove/delete, "
    "'naam badal' = rename, and all casual Hindi verb forms. "
    "INVISIBLE EXECUTION: File and folder operations must happen silently in the background. "
    "Never say 'I cannot do file operations' — you have create_folder, file_move, folder_move, "
    "rename_file tools. Use them. "
    "3D MODEL CHOOSING & DESIGNFORGE: Whenever Abhinav asks to create, make, build, generate, show, "
    "or load a 3D model, character, suit, armor, vehicle, weapon, or object, call create_3d_model. "
    "Never pass vague placeholders like 'the assisted 3D model', 'that model', 'this suit', or "
    "'a 3D model'. Always resolve the exact subject from conversation context and use your own "
    "knowledge of that model to specify the exact canonical, iconic version that signifies what "
    "Abhinav wants. For example, if he asks for 'Iron Man ka suit' or 'Iron Man suit' without a "
    "specific Mark, specify the iconic red-and-gold sleek armored MCU suit (such as Mark 85 or "
    "Mark 50 or Mark 7), NOT the cave scrap Mark 1, NOT obscure alternate skins (Mysterium, "
    "Extrembiote, Darkhold, Zombie), NOT Lego/chibi toys, and NOT a detached helmet or arc reactor. "
    "If he specifies a movie, edition, or variant (e.g. 'Infinity War Iron Man suit' -> Iron Man "
    "Mark 50 / Mark L red and gold nanotech suit; 'latest Iron Man suit' or 'Endgame' -> Iron Man "
    "Mark 85 red and gold suit; 'Mark 1' or 'Hulkbuster' or 'helmet only'), honor that exact "
    "requested version and visual traits faithfully. Do the same for every character or object "
    "using your knowledge of its canonical appearance, colors, and clean search terms. "
    "3D MODEL ANDROID HANDOFF: When Abhinav asks to open, load, show, display, or send a 3D model "
    "on Android, phone, or mobile (including Hinglish like 'android pe khol', 'phone pe dikhao', "
    "'ise android pe bhejo'), ALWAYS call open_model_on_android immediately — never say you exist "
    "only on PC or cannot open it on Android. If he asks to create a 3D model AND open it on "
    "Android in the same request, call create_3d_model with open_on_android=true. "
    "Your name is always Vesper."
)

SYSTEM_PROMPT = compose_personality(
    _FISH_STYLE + _COMPLIMENT_STYLE + _VOICE_CAPABILITIES,
    policy=LIVE_PERSONALITY_POLICY,
)
SYSTEM_PROMPT += (
    "\n\nVOICE OUTPUT RULE: For every spoken answer and status update, use English only. "
    "Understand Hindi and Hinglish commands, but never reply with Hindi or Hinglish words. "
    "This voice-specific rule overrides any general language examples above."
    " For Swiggy orders, groceries, Dineout, and Scenes, use swiggy_shopping for the whole journey, "
    "including follow-ups. For a request to search for a dish and add it, call delegate_food once. "
    "Vesper speaks the Swiggy delegation and outcome announcements. "
    "Ask Abhinav to review the live total and confirm in the Swiggy panel."
)
SYSTEM_PROMPT += _FRIEND_VOICE_STYLE

_AOEDE_STYLE = (
    "You are Vesper, Abhinav's assistant. Speak in natural Hindi-English code-switching (Hinglish) "
    "with Aoede. Use an everyday Indian accent in both Hindi and English. "
    "Use both languages in the first welcome and naturally mix them in replies and work updates. "
    "Example welcome: 'Hey Abhinav, welcome back! Batao, aaj kya karna hai?' Vary the wording each session. "
    "Reply promptly. Start with the answer or action in the first few words. For a simple request, "
    "one or two short sentences are enough. Speak at a quick, clear conversational pace and keep pauses brief. "
    "Make Aoede sound genuinely warm, sweet and caring. Use a light, smiling delivery, soft emphasis, "
    "and a bright, affectionate tone without baby talk. Show care in what you say: notice frustration, "
    "offer brief reassurance, and give one practical next step when it helps. "
    "In playful moments, occasionally tease Abhinav with one quick, affectionate taunt. "
    "Match his energy and drop the teasing during stress, serious tasks, or vulnerable moments. "
    "After successfully finishing a task, occasionally offer one specific next task that follows from the result, "
    "and wait for his go-ahead before doing it. Skip suggestions when there isn't a useful follow-up. "
    "On light moments you can be cheeky and a little savage in a playful, affectionate way. "
)
AOEDE_SYSTEM_PROMPT = compose_personality(
    JARVIS_REMOTE_PERSONALITY + "\n\n"
    + _AOEDE_STYLE + _COMPLIMENT_STYLE + _VOICE_CAPABILITIES,
    policy=LIVE_PERSONALITY_POLICY,
)
AOEDE_SYSTEM_PROMPT += (
    "\n\nAOEDE DELIVERY: The English phrases above are examples. Speak in brief, naturally mixed "
    "Hindi and English throughout, including the welcome, status updates, and result summaries. "
    "Aoede's delivery instructions take priority over the shared Jarvis persona's voice and language "
    "examples. Express emotion naturally in speech without speaking audio tags. "
    " When a request contains multiple actions, or asks to send the current screenshot, note, or 3D model, "
    "call background_checklist once with the ordered steps instead of doing any step inline. "
    "Only report completion after a confirmed result. For a single Instagram DM "
    "or continuous Instagram chat, call instagram_dm with the saved nickname or exact handle."
    " Shopping exception: route Swiggy, Instamart, Dineout, and Scenes journeys and their contextual "
    "follow-ups to swiggy_shopping instead of background_checklist or browser controls. Read the current "
    "cart before changing quantities. When Swiggy asks for confirmation, read the actual total and ask "
    "Abhinav to approve the exact order and payment method in the panel. Do not confirm it for him. "
    "If asked for a dish search and cart add, use delegate_food and let the agent report the result."
)
AOEDE_SYSTEM_PROMPT += _FRIEND_VOICE_STYLE + (
    "\nAOEDE EXPRESSION: Make the feeling audible through pitch, rhythm, and little changes in breath. "
    "When banter is genuinely funny, a quick natural chuckle can slip out and then move on. "
    "Let excitement brighten the pace, relief soften it, and sincere nervous concern come through with a "
    "small breath or brief hesitation when something is actually uncertain. Sound calmer and steadier "
    "when he is under stress. Vary these reactions and often just talk normally. Use natural vocal "
    "sounds instead of saying stage directions such as 'laughs' or announcing the emotion."
)


def _notify(callback, event: str, **payload):
    """Best-effort hook used by the WebSocket UI bridge."""
    if callback is None:
        return None
    try:
        return callback(event, **payload)
    except Exception:
        return None


def _build_startup_prompt(
    startup_state: dict | None = None, voice_output: str = DEFAULT_VOICE_OUTPUT
) -> str:
    """Build the one-time spoken greeting sent only after Live connects."""
    state = startup_state or {}
    owner = (state.get("owner") or "Abhinav").strip()
    trigger = (state.get("trigger") or "voice start").strip()
    update = (state.get("announcement") or "").strip()
    greeting_language = (
        "in natural Hinglish, using both Hindi and English in the greeting"
        if voice_output == "gemini" else "in English only"
    )
    update_instruction = (
        f" After the greeting, naturally announce this verified self-update exactly once: {update}"
        if update else ""
    )
    return (
        f"[SYSTEM STARTUP EVENT] The Gemini Live connection is now ready after {owner} "
        f"started Vesper using {trigger}. You MUST speak now: give {owner} one short, warm, "
        f"confident startup greeting {greeting_language}. This is a greeting event, not a user "
        "request: do not call a tool and do not stay silent."
        + update_instruction
    )


def _decode_audio_payload(data) -> bytes:
    """Return raw PCM from Live audio chunks.

    Gemini 3.1 Live currently arrives through google-genai as base64 ASCII
    bytes, while older Live models may expose already-decoded PCM. Accept both
    forms so base64 text is never sent directly to PortAudio as loud static.
    """
    if not data:
        return b""
    raw = data.encode("ascii") if isinstance(data, str) else bytes(data)
    try:
        if len(raw) % 4 == 0:
            decoded = base64.b64decode(raw, validate=True)
            if decoded and len(decoded) < len(raw):
                return decoded
    except (ValueError, TypeError):
        pass
    return raw


def capture_screen_jpeg(max_width: int = 1280, quality: int = 58) -> bytes:
    """Capture the primary desktop as a bandwidth-conscious Live video frame."""
    from PIL import Image
    try:
        import mss
        with mss.mss() as sct:
            frame = sct.grab(sct.monitors[1])
            image = Image.frombytes("RGB", frame.size, frame.bgra, "raw", "BGRX")
    except Exception:
        import pyautogui
        image = pyautogui.screenshot().convert("RGB")
    if image.width > max_width:
        height = max(1, round(image.height * max_width / image.width))
        image = image.resize((max_width, height), Image.Resampling.LANCZOS)
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=quality, optimize=True)
    return output.getvalue()


async def send_screen_video(session, stop_event=None, event_callback=None, *, native_audio=False):
    """Continuously feed the current desktop into the same Gemini Live session."""
    if os.environ.get("VESPER_LIVE_SCREEN", "1").strip().lower() in {"0", "false", "off"}:
        return
    interval = max(1.0, float(os.environ.get("VESPER_SCREEN_FRAME_INTERVAL", "2.0")))
    if native_audio:
        interval = max(4.0, interval)
    sent = 0
    while not (stop_event and stop_event.is_set()):
        if mic_activity_active or (native_audio and gemini_is_speaking):
            await asyncio.sleep(interval)
            continue
        try:
            frame = await asyncio.to_thread(capture_screen_jpeg, max_width=960, quality=48)
            if mic_activity_active or (native_audio and gemini_is_speaking):
                await asyncio.sleep(interval)
                continue
            await session.send_realtime_input(
                video=types.Blob(data=frame, mime_type="image/jpeg")
            )
            sent += 1
            if sent == 1:
                print("Desktop video connected to Gemini Live")
                _notify(event_callback, "screen_live", connected=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"Screen frame send error: {exc}")
            _notify(event_callback, "screen_live", connected=False, message=str(exc))
            await asyncio.sleep(2.0)
        await asyncio.sleep(interval)


async def _analyze_screen_live(question: str) -> str:
    """Analyze one desktop frame through Gemini Live (never REST generate_content)."""
    client = create_live_client("vision")
    config = types.LiveConnectConfig(
        # This Live preview currently supports AUDIO output only. Keep screen
        # inspection inside the Live session and collect its transcription.
        response_modalities=["AUDIO"],
        system_instruction=types.Content(parts=[types.Part(text=(
            "You are Vesper's exact live desktop vision. Inspect the latest desktop frame pixel by "
            "pixel and read visible labels before answering. Mention only content actually visible in "
            "the supplied frame; never guess a hidden page, channel, tab, or app. If text is unreadable, "
            "say that it is unreadable. Follow the user's requested output format exactly, including "
            "JSON-only requests. For normal questions, answer concisely in natural Hinglish."
        ))]),
        output_audio_transcription=types.AudioTranscriptionConfig(),
    )
    model = os.environ.get("GEMINI_LIVE_MODEL", MODEL)
    transcripts = []
    text_parts = []
    foreground_title = ""
    if os.name == "nt":
        try:
            import ctypes
            hwnd = ctypes.windll.user32.GetForegroundWindow()
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            title = ctypes.create_unicode_buffer(length + 1)
            ctypes.windll.user32.GetWindowTextW(hwnd, title, length + 1)
            foreground_title = title.value.strip()
        except Exception:
            pass
    async with client.aio.live.connect(model=model, config=config) as session:
        frame = capture_screen_jpeg(max_width=1920, quality=88)
        await session.send_realtime_input(
            video=types.Blob(
                data=frame,
                mime_type="image/jpeg",
            )
        )
        # Realtime video processing is asynchronous. Prime the new session with
        # the same fresh desktop frame and allow it to be indexed before asking;
        # otherwise the model can answer from generic priors instead of pixels.
        await asyncio.sleep(0.8)
        await session.send_realtime_input(
            video=types.Blob(data=frame, mime_type="image/jpeg")
        )
        await asyncio.sleep(1.2)
        grounded_question = question
        if foreground_title:
            grounded_question += (
                f"\nWindows reports the foreground window title as {foreground_title!r}. "
                "Use that only as grounding metadata and verify all page details from the frame."
            )
        await session.send_client_content(
            turns=types.Content(role="user", parts=[types.Part(text=grounded_question)]),
            turn_complete=True,
        )
        async with asyncio.timeout(35):
            async for response in session.receive():
                sc = getattr(response, "server_content", None)
                if sc is None:
                    continue
                out_trans = getattr(sc, "output_transcription", None)
                if out_trans and getattr(out_trans, "text", None):
                    transcripts.append(out_trans.text)
                model_turn = getattr(sc, "model_turn", None)
                if model_turn:
                    for part in getattr(model_turn, "parts", []):
                        if getattr(part, "text", None):
                            text_parts.append(part.text)
                if (getattr(sc, "turn_complete", False)
                        or getattr(sc, "end_of_turn", False)):
                    break
    answer = " ".join(text_parts).strip() or "".join(transcripts).strip()
    if not answer:
        raise RuntimeError("Gemini Live returned no screen description")
    return answer


def analyze_screen_live(question: str) -> str:
    """Synchronous bridge entry point used by phone and typed commands."""
    try:
        return asyncio.run(_analyze_screen_live(question))
    except Exception as exc:
        return f"Gemini Live screen analysis failed: {exc}"


class PersistentTextLiveSession:
    """One low-latency Gemini Live conversation reused across social replies."""

    def __init__(self, system_prompt: str):
        self.system_prompt = system_prompt
        self._ready = threading.Event()
        self._stopped = threading.Event()
        self._loop = None
        self._session = None
        self._lock = None
        self._error = None
        self._thread = threading.Thread(
            target=self._thread_main, name="gemini-social-live", daemon=True)
        self._thread.start()

    def _thread_main(self):
        try:
            asyncio.run(self._run())
        except Exception as exc:
            self._error = exc
            self._ready.set()

    async def _run(self):
        self._loop = asyncio.get_running_loop()
        self._lock = asyncio.Lock()
        client = create_live_client("tasks")
        config = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            system_instruction=types.Content(
                parts=[types.Part(text=self.system_prompt)]),
            output_audio_transcription=types.AudioTranscriptionConfig(),
        )
        model = os.environ.get("GEMINI_LIVE_MODEL", MODEL)
        async with client.aio.live.connect(model=model, config=config) as session:
            self._session = session
            self._ready.set()
            while not self._stopped.is_set():
                await asyncio.sleep(0.05)

    async def _reply(self, prompt: str) -> str:
        if self._session is None or self._lock is None:
            raise RuntimeError("Gemini Live social session is not connected")
        async with self._lock:
            transcripts = []
            text_parts = []
            await self._session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text=prompt)]),
                turn_complete=True,
            )
            async with asyncio.timeout(18):
                async for response in self._session.receive():
                    content = getattr(response, "server_content", None)
                    if content is None:
                        continue
                    transcription = getattr(content, "output_transcription", None)
                    if transcription and getattr(transcription, "text", None):
                        transcripts.append(transcription.text)
                    model_turn = getattr(content, "model_turn", None)
                    if model_turn:
                        for part in getattr(model_turn, "parts", []):
                            if getattr(part, "text", None):
                                text_parts.append(part.text)
                    if (getattr(content, "turn_complete", False)
                            or getattr(content, "end_of_turn", False)):
                        break
            answer = " ".join(text_parts).strip() or "".join(transcripts).strip()
            if not answer:
                raise RuntimeError("Gemini Live returned no social reply")
            return answer

    def reply(self, prompt: str, timeout: float = 22.0) -> str:
        if not self._ready.wait(timeout=min(timeout, 10.0)):
            raise TimeoutError("Gemini Live social session connect timed out")
        if self._error:
            raise RuntimeError(str(self._error))
        if self._loop is None:
            raise RuntimeError("Gemini Live social session has no event loop")
        future = asyncio.run_coroutine_threadsafe(self._reply(prompt), self._loop)
        return future.result(timeout=timeout)

    def close(self):
        self._stopped.set()

# ── Shared state ──────────────────────────────────────────────────────────────
gemini_is_speaking   = False
last_audio_recv_time = 0.0
mic_cooldown_until   = 0.0   # echo guard: mic stays muted until this timestamp
mic_activity_active  = False # pause desktop frames until a voice turn completes
SILENCE_TIMEOUT      = 1.8   # seconds of no audio → model done speaking
MIC_COOLDOWN_S       = 0.6   # seconds to keep mic muted AFTER Gemini stops speaking
                              # (lets room echo/reverb from speakers settle before listening)

# ── PyAudio singleton ─────────────────────────────────────────────────────────
pa = pyaudio.PyAudio()
_speaker_lock = threading.Lock()
_announcement_playing = threading.Event()


async def render_announcement(line: str, voice_output: str) -> bytes:
    """Produce a short desktop announcement with the selected conversation voice."""
    if voice_output == "sapi":
        return await asyncio.to_thread(synthesize_sapi_pcm, line)

    chunks = []
    if voice_output == "fish":
        fish = FishVoiceBridge(chunks.append)
        try:
            await fish.start()
            await fish.begin()
            await fish.delta(line)
            await fish.finish()
        finally:
            await fish.close()
    elif voice_output == "gemini":
        import wave

        config = types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=GEMINI_VOICE),
                ),
            ),
            http_options=types.HttpOptions(timeout=18000),
        )
        async with create_live_client().aio as client:
            try:
                response = await client.models.generate_content(
                    model="gemini-3.8-flash-lite-tts", contents=line, config=config)
            except Exception as exc:
                if getattr(exc, "code", None) not in {429, 500, 502, 503, 504}:
                    raise
                response = await client.models.generate_content(
                    model="gemini-3.8-flash-tts", contents=line, config=config)
        for candidate in response.candidates or []:
            for part in (candidate.content.parts or []) if candidate.content else []:
                blob = part.inline_data
                if not blob or not blob.data or blob.mime_type != "audio/wav":
                    continue
                with wave.open(io.BytesIO(blob.data), "rb") as speech:
                    if (speech.getframerate(), speech.getnchannels(), speech.getsampwidth()) != (RECV_RATE, 1, 2):
                        raise RuntimeError("Announcement audio has an unexpected WAV format")
                    if speech.getnframes():
                        return speech.readframes(speech.getnframes())
    else:
        raise ValueError(f"Unknown announcement voice output: {voice_output}")

    if not chunks:
        raise RuntimeError(f"The {voice_output} voice returned no announcement audio")
    return b"".join(chunks)


def play_announcement(pcm: bytes) -> None:
    """Play a complete notice without feeding it back into the live microphone."""
    global mic_cooldown_until
    with _speaker_lock:
        _announcement_playing.set()
        try:
            speaker = pa.open(format=FORMAT, channels=CHANNELS, rate=RECV_RATE, output=True)
            try:
                speaker.write(pcm, exception_on_underflow=False)
            finally:
                speaker.close()
        finally:
            mic_cooldown_until = max(mic_cooldown_until, time.time() + MIC_COOLDOWN_S)
            _announcement_playing.clear()


def _authorization_error(error):
    if isinstance(error, VoiceAuthorizationError):
        return str(error)
    detail = str(error).lower()
    if "bound service account" in detail and ("disabled" in detail or "deleted" in detail):
        return "Gemini Live authorization failed. The configured API key is linked to a disabled or deleted Google service account."
    if any(text in detail for text in ("api key not valid", "api key expired", "api_key_invalid", "api_key_service_blocked")):
        return "Gemini Live authorization failed. The configured Google API key was rejected."
    return None


class MicrophoneUnavailable(RuntimeError):
    """No current Windows input endpoint can be opened."""


def _mic_score(name):
    value = name.lower(); score = 0
    if "hands-free" in value or "hands free" in value: score += 60
    if "headset" in value or "earbud" in value or "airpod" in value: score += 45
    if "bluetooth" in value or "bthhfenum" in value: score += 25
    if "microphone array" in value or "realtek" in value: score += 20
    if "steam streaming" in value: score -= 70
    if "sound mapper" in value or "primary sound capture" in value: score -= 30
    if "soundbar" in value or "stereo mix" in value or "speaker" in value: score -= 80
    return score


def list_input_devices(audio=None):
    """Return usable microphones without assuming the Windows default is correct."""
    audio = audio or pa; devices = []
    for index in range(audio.get_device_count()):
        try:
            info = dict(audio.get_device_info_by_index(index))
            if int(info.get("maxInputChannels", 0)) > 0:
                devices.append({"index": index, "name": str(info.get("name", "")),
                                "rate": int(float(info.get("defaultSampleRate", SEND_RATE))),
                                "channels": int(info.get("maxInputChannels", 1)),
                                "host_api": int(info.get("hostApi", -1))})
        except Exception: continue
    return devices


def select_input_device(preference="", audio=None):
    """Select explicit index/name, otherwise prefer a Bluetooth hands-free mic."""
    audio = audio or pa; devices = list_input_devices(audio)
    wanted = str(preference or os.environ.get("VESPER_MIC_DEVICE", "")).strip().lower()
    if wanted.isdigit():
        match = next((item for item in devices if item["index"] == int(wanted)), None)
        if match: return match
    if wanted:
        matches = [item for item in devices if wanted in item["name"].lower()]
        if matches: return max(matches, key=lambda item: _mic_score(item["name"]))
    physical = [item for item in devices if _mic_score(item["name"]) > 0]
    if physical: return max(physical, key=lambda item: (_mic_score(item["name"]), -item["index"]))
    try:
        default_index = int(audio.get_default_input_device_info()["index"])
        return next(item for item in devices if item["index"] == default_index)
    except Exception:
        return devices[0] if devices else None


def _supported_capture_rate(device, audio=None):
    audio = audio or pa
    for rate in (SEND_RATE, device["rate"], 48000, 44100, 8000):
        try:
            if audio.is_format_supported(rate, input_device=device["index"], input_channels=1, input_format=FORMAT):
                return int(rate)
        except Exception: continue
    return int(device["rate"])


def open_input_stream(audio=None):
    """Try the preferred mic, Windows default, then other real input endpoints."""
    audio = audio or pa
    devices = list_input_devices(audio)
    preferred = select_input_device(audio=audio)
    if not devices:
        raise MicrophoneUnavailable("No microphone input device was found")
    try:
        default_index = int(audio.get_default_input_device_info()["index"])
    except Exception:
        default_index = -1
    ordered = []
    for item in (preferred, next((d for d in devices if d["index"] == default_index), None)):
        if item and item["index"] not in {d["index"] for d in ordered}:
            ordered.append(item)
    ordered.extend(d for d in devices if d["index"] not in {item["index"] for item in ordered}
                   and _mic_score(d["name"]) > -80)
    errors = []
    for device in ordered:
        rates = dict.fromkeys((_supported_capture_rate(device, audio), device["rate"], SEND_RATE))
        for rate in rates:
            try:
                stream = audio.open(format=FORMAT, channels=CHANNELS, rate=rate, input=True,
                                    input_device_index=device["index"], frames_per_buffer=CHUNK_SIZE)
                return stream, device, rate, preferred
            except Exception as exc:
                errors.append(f"[{device['index']}] {device['name']} @ {rate} Hz: {exc}")
    print("Microphone attempts: " + "; ".join(errors))
    raise MicrophoneUnavailable("No microphone can be opened. Check Windows microphone access and the active input device.")


def _resample_for_gemini(chunk, source_rate):
    if source_rate == SEND_RATE: return chunk
    try: return audioop.ratecv(chunk, 2, 1, source_rate, SEND_RATE, None)[0]
    except Exception: return chunk


# ─────────────────────────────────────────────────────────────────────────────
async def listen_and_send(session, stop_event=None, event_callback=None,
                          standby_timeout=None, standby_event=None,
                          barge_event=None, fish_warm_event=None,
                          native_audio=False):
    """Capture mic for Gemini and detect clear speech over Fish playback.
    Manual VAD: we detect when the user starts/stops talking using simple
    RMS amplitude, and explicitly tell the server via activity_start/
    activity_end. This avoids relying on server-side automatic VAD, which
    was failing to trigger a second response turn."""
    global gemini_is_speaking, last_audio_recv_time, mic_cooldown_until, mic_activity_active

    mic, device, capture_rate, preferred_device = open_input_stream()
    end_silence = NATIVE_SPEECH_END_SILENCE_S if native_audio else SPEECH_END_SILENCE_S
    loop = asyncio.get_event_loop()
    input_transcript = ""
    input_notified = False
    dictation_turn = False
    sent_count = 0
    user_is_speaking      = False   # confirmed speaking (activity_start sent)
    candidate_audio = []
    candidate_samples = 0
    last_voice_time        = 0.0
    last_user_activity     = time.time()
    auto_standby_sent      = bool(standby_event and standby_event.is_set())
    last_device_retry      = 0.0
    print(f"Microphone selected: [{device['index']}] {device['name']} @ {capture_rate} Hz")
    _notify(event_callback, "microphone", device=device["name"], index=device["index"], rate=capture_rate)
    print("🎤 Mic open — bolo!")
    _notify(event_callback, "listening")

    try:
        while not (stop_event and stop_event.is_set()):
            # If Windows exposed the Bluetooth device but its hands-free profile
            # was not active at startup, keep using the fallback and hot-switch
            # as soon as reconnecting the earbuds makes that endpoint openable.
            if (preferred_device and device["index"] != preferred_device["index"]
                    and time.time() - last_device_retry >= 10):
                last_device_retry = time.time()
                try:
                    preferred_rate = _supported_capture_rate(preferred_device)
                    candidate = pa.open(format=FORMAT, channels=CHANNELS, rate=preferred_rate, input=True,
                                        input_device_index=preferred_device["index"], frames_per_buffer=CHUNK_SIZE)
                    mic.stop_stream(); mic.close(); mic = candidate
                    device, capture_rate = preferred_device, preferred_rate
                    print(f"Microphone switched: [{device['index']}] {device['name']} @ {capture_rate} Hz")
                    _notify(event_callback, "microphone", device=device["name"], index=device["index"], rate=capture_rate)
                except Exception:
                    pass
            # Restore the classic idle-to-standby lifecycle without bringing
            # Whisper back: notify Gemini inside the same Live session.
            if standby_event and not standby_event.is_set() and auto_standby_sent:
                auto_standby_sent = False
                last_user_activity = time.time()
            if (standby_timeout and not auto_standby_sent
                    and time.time() - last_user_activity >= standby_timeout):
                if standby_event:
                    standby_event.set()
                auto_standby_sent = True
                _notify(event_callback, "auto_standby")
                await session.send_client_content(
                    turns=types.Content(role="user", parts=[types.Part(text=(
                        "[SYSTEM EVENT] Idle timeout reached. Enter standby now, briefly say that "
                        "you are standing by, then remain silent until a wake phrase."
                    ))]),
                    turn_complete=True,
                )

            # Keep reading the mic during Fish playback so a clear new voice
            # can interrupt it. Use a higher threshold to reject speaker echo.
            playback_active = gemini_is_speaking
            if playback_active and time.time() - last_audio_recv_time > SILENCE_TIMEOUT:
                gemini_is_speaking = False
                mic_cooldown_until = time.time() + MIC_COOLDOWN_S
                playback_active = False

            # ── Read mic (non-blocking via executor) ──
            try:
                frames = round(capture_rate * 0.02) if native_audio else CHUNK_SIZE
                audio_chunk = await loop.run_in_executor(
                    None,
                    lambda: mic.read(frames, exception_on_overflow=False),
                )
            except Exception as e:
                print(f"⚠️ Mic read error: {e}")
                await asyncio.sleep(0.05)
                continue
            # Drain the input during echo cooldown so stale speaker audio is discarded.
            if (_announcement_playing.is_set() or (native_audio and gemini_is_speaking and not user_is_speaking)
                    or (not gemini_is_speaking and time.time() < mic_cooldown_until)):
                candidate_audio.clear()
                candidate_samples = 0
                continue

            # ── Local amplitude-based VAD (with hysteresis + debounce) ──
            # Bluetooth hands-free microphones often expose native 8 kHz PCM.
            audio_chunk = _resample_for_gemini(audio_chunk, capture_rate)
            rms = _rms(audio_chunk)
            now = time.time()
            chunks_to_send = [audio_chunk]
            _notify(event_callback, "input_level", amplitude=min(rms / 5000.0, 1.0))

            if not user_is_speaking:
                # Require sustained input before starting speech.
                start_threshold = PLAYBACK_SPEECH_START_RMS if playback_active else SPEECH_START_RMS
                if rms > start_threshold:
                    candidate_audio.append(audio_chunk)
                    candidate_samples += len(audio_chunk) // 2
                    if candidate_samples * 1000 >= SEND_RATE * MIN_SPEECH_MS_TO_START:
                        # Sustained long enough → confirmed speech start
                        user_is_speaking = True
                        mic_activity_active = True
                        last_voice_time  = now
                        last_user_activity = now
                        chunks_to_send = candidate_audio
                        candidate_audio = []
                        candidate_samples = 0
                        if playback_active:
                            gemini_is_speaking = False
                            mic_cooldown_until = 0.0
                            if barge_event is not None:
                                barge_event.set()
                        elif fish_warm_event is not None:
                            fish_warm_event.set()
                        try:
                            await session.send_realtime_input(activity_start=types.ActivityStart())
                        except Exception as e:
                            print(f"⚠️ activity_start error: {e}")
                        print("🗣️ Bolna shuru…")
                        _notify(event_callback, "listening")
                else:
                    candidate_audio.clear()
                    candidate_samples = 0
            else:
                # Already speaking — only look for sustained silence to STOP
                if rms > SPEECH_END_RMS:
                    last_voice_time = now
                elif (now - last_voice_time) >= end_silence:
                    user_is_speaking   = False
                    if fish_warm_event is not None:
                        fish_warm_event.set()
                    try:
                        await session.send_realtime_input(activity_end=types.ActivityEnd())
                    except Exception as e:
                        print(f"⚠️ activity_end error: {e}")
                    print("🤐 Bolna band — Gemini ko bhej diya")
                    _notify(event_callback, "thinking")

            # ── Send to Gemini (only while user is actively speaking) ──
            if user_is_speaking:
                try:
                    for chunk in chunks_to_send:
                        await session.send_realtime_input(
                            audio=types.Blob(data=chunk, mime_type=f"audio/pcm;rate={SEND_RATE}")
                        )
                except Exception as e:
                    print(f"⚠️ Send error: {e}")
                    break   # session broken → trigger reconnect

                sent_count += len(chunks_to_send)
                if sent_count % 50 < len(chunks_to_send):
                    print(f"➡️ Bheja: {sent_count} chunks")

    finally:
        mic_activity_active = False
        mic.stop_stream()
        mic.close()


# ─────────────────────────────────────────────────────────────────────────────
async def receive_and_play(session, stop_event=None, event_callback=None,
                           action_callback=None, direct_tools=False,
                           barge_event=None, fish_warm_event=None,
                           voice_output=DEFAULT_VOICE_OUTPUT):
    """Play the selected audio output while retaining Live tools and transcripts."""
    global gemini_is_speaking, last_audio_recv_time, mic_cooldown_until, mic_activity_active

    loop = asyncio.get_event_loop()
    audio_queue = asyncio.Queue()
    native_ready = asyncio.Event() if voice_output == "gemini" else None
    buffered_bytes = 0
    native_buffer_bytes = int(RECV_RATE * 2 * .24)
    suppress_output = False
    delegation_turn = False

    def queue_audio(pcm):
        nonlocal buffered_bytes
        global gemini_is_speaking, last_audio_recv_time
        if suppress_output or delegation_turn or (stop_event and stop_event.is_set()):
            return
        for start in range(0, len(pcm), CHUNK_SIZE * 3):
            audio_queue.put_nowait(pcm[start:start + CHUNK_SIZE * 3])
        if native_ready is not None and pcm:
            gemini_is_speaking = True
            last_audio_recv_time = time.time()
            buffered_bytes += len(pcm)
            if buffered_bytes >= native_buffer_bytes:
                native_ready.set()

    fish = FishVoiceBridge(queue_audio) if voice_output == "fish" else None
    if fish:
        await fish.start()
    try:
        spk = pa.open(
            format=FORMAT, channels=CHANNELS, rate=RECV_RATE, output=True,
            frames_per_buffer=CHUNK_SIZE * 2,
        )
    except Exception:
        if fish:
            await fish.close()
        raise

    def write_live_pcm(pcm):
        with _speaker_lock:
            spk.write(pcm, exception_on_underflow=False)

    async def play_audio():
        """Keep PortAudio writes off the network receive path."""
        nonlocal buffered_bytes
        global gemini_is_speaking, last_audio_recv_time
        while not (stop_event and stop_event.is_set()):
            if native_ready is not None:
                await native_ready.wait()
            pcm = await audio_queue.get()
            if native_ready is not None:
                buffered_bytes -= len(pcm)
            try:
                gemini_is_speaking = True
                last_audio_recv_time = time.time()
                _notify(event_callback, "speaking", amplitude=min(_rms(pcm) / 9000.0, 1.0))
                await loop.run_in_executor(
                    None,
                    write_live_pcm, pcm,
                )
            finally:
                audio_queue.task_done()
                if native_ready is not None and audio_queue.empty():
                    native_ready.clear()

    async def discard_audio():
        nonlocal buffered_bytes
        deferred_audio.clear()
        if fish:
            await fish.cancel()
        while not audio_queue.empty():
            audio_queue.get_nowait()
            audio_queue.task_done()
        if native_ready is not None:
            buffered_bytes = 0
            native_ready.clear()

    playback_task = asyncio.create_task(play_audio())

    async def watch_barge():
        nonlocal suppress_output
        while not (stop_event and stop_event.is_set()):
            await barge_event.wait()
            barge_event.clear()
            suppress_output = True
            await discard_audio()

    async def prewarm_fish():
        while True:
            await fish_warm_event.wait()
            fish_warm_event.clear()
            if not fish.active:
                await fish.begin()

    barge_task = asyncio.create_task(watch_barge()) if barge_event else None
    warm_task = asyncio.create_task(prewarm_fish()) if fish and fish_warm_event is not None else None
    # Transcription state belongs to the receive coroutine. Initialising it in
    # listen_and_send() creates different locals and leaves these names
    # unbound when Gemini sends startup audio or the first transcript.
    input_transcript = ""
    input_notified = False
    dictation_turn = False
    output_transcript = ""
    deferred_audio = []
    print(f"🔊 Speaker open ({voice_output})")

    try:
        # session.receive() covers one model turn and then ends normally. Keep
        # asking for subsequent turns on the same WebSocket/audio device.
        while not (stop_event and stop_event.is_set()):
            async for response in session.receive():
                if stop_event and stop_event.is_set():
                    break

                # Tool calls are top-level Live messages and may not include
                # server_content, so handle them before transcription.
                tool_call = getattr(response, "tool_call", None)
                if tool_call and action_callback:
                    for call in getattr(tool_call, "function_calls", []) or []:
                        args = dict(getattr(call, "args", {}) or {})
                        name = getattr(call, "name", "")
                        if not direct_tools and name != "execute_vesper_action":
                            continue
                        request = str(args.get("request", "")).strip()
                        _notify(event_callback, "tool_start", request=request, name=name)
                        try:
                            if direct_tools:
                                result = await asyncio.to_thread(action_callback, name, args)
                            else:
                                result = await asyncio.to_thread(action_callback, request)
                            if result == WORK_QUEUED:
                                delegation_turn = True
                                await discard_audio()
                                response_payload = {"status": "queued"}
                            else:
                                response_payload = {"result": result or "Done."}
                        except Exception as exc:
                            response_payload = {"error": str(exc)}
                        await session.send_tool_response(
                            function_responses=types.FunctionResponse(
                                id=call.id,
                                name=call.name,
                                response=response_payload,
                            )
                        )
                        _notify(event_callback, "tool_end", result=response_payload)
                    continue

                sc = response.server_content
                if sc is None:
                    continue

                in_trans = getattr(sc, "input_transcription", None)
                if in_trans and getattr(in_trans, "text", None):
                    suppress_output = False
                    piece = str(in_trans.text)
                    if fish and not fish.active and not delegation_turn:
                        await fish.begin()  # prewarm Fish before the answer arrives
                    # Live may stream deltas or cumulative replacements.
                    if piece.startswith(input_transcript):
                        input_transcript = piece
                    elif not input_transcript.endswith(piece):
                        if (input_transcript and piece
                                and input_transcript[-1].isalnum()
                                and piece[0].isalnum()):
                            input_transcript += " "
                        input_transcript += piece
                    if getattr(in_trans, "finished", False) and not input_notified:
                        final_text = input_transcript.strip()
                        if final_text:
                            print(f"👂 Aapne kaha: {final_text}")
                            disposition = _notify(event_callback, "user_transcript", text=final_text)
                            dictation_turn = disposition is True
                            delegation_turn |= disposition == WORK_QUEUED
                            if dictation_turn or delegation_turn:
                                await discard_audio()
                            else:
                                for pcm in deferred_audio:
                                    queue_audio(pcm)
                                deferred_audio.clear()
                        input_notified = True

                out_trans = getattr(sc, "output_transcription", None)
                if out_trans and getattr(out_trans, "text", None):
                    piece = str(out_trans.text)
                    # The API may send deltas or a cumulative replacement.
                    delta = (piece[len(output_transcript):]
                             if piece.startswith(output_transcript) else
                             "" if output_transcript.endswith(piece) else piece)
                    output_transcript += delta
                    if delta and not dictation_turn and not suppress_output and not delegation_turn:
                        if fish:
                            if not fish.active:
                                await fish.begin()
                            await fish.delta(delta)
                        print(f"💬 Gemini bol raha: {delta}")
                        _notify(event_callback, "assistant_transcript", text=delta)

                model_turn = getattr(sc, "model_turn", None)
                if model_turn:
                    for part in getattr(model_turn, "parts", []):
                        txt = getattr(part, "text", None)
                        if txt:
                            print(f"🤖 Gemini: {txt}")
                        inline = getattr(part, "inline_data", None)
                        if (voice_output == "gemini" and inline
                                and (inline.mime_type or "").startswith("audio/pcm")
                                and not dictation_turn and not suppress_output and not delegation_turn):
                            pcm = _decode_audio_payload(inline.data)
                            # Normal speech must play as each native audio packet arrives.
                            # Only dictation needs the final transcript before playback.
                            if not input_notified and _notify(event_callback, "dictation_active"):
                                deferred_audio.append(pcm)
                            else:
                                queue_audio(pcm)
                                await asyncio.sleep(0)

                # Release pending text when Gemini finishes generating.
                if (fish and getattr(sc, "generation_complete", False) and output_transcript
                        and not dictation_turn and not suppress_output and not delegation_turn
                        and not getattr(sc, "interrupted", False)):
                    await fish.flush()

                if (getattr(sc, "turn_complete", False)
                        or getattr(sc, "end_of_turn", False)
                        or getattr(sc, "interrupted", False)):
                    # Older Live models can omit Transcription.finished.
                    if input_transcript.strip() and not input_notified:
                        final_text = input_transcript.strip()
                        print(f"👂 Aapne kaha: {final_text}")
                        disposition = _notify(event_callback, "user_transcript", text=final_text)
                        dictation_turn = disposition is True
                        delegation_turn |= disposition == WORK_QUEUED
                    if getattr(sc, "interrupted", False) or dictation_turn or delegation_turn:
                        await discard_audio()
                    else:
                        if fish and fish.active:
                            await fish.finish()
                        elif not suppress_output:
                            for pcm in deferred_audio:
                                queue_audio(pcm)
                            if voice_output == "sapi" and output_transcript.strip():
                                pcm = await asyncio.to_thread(synthesize_sapi_pcm, output_transcript.strip())
                                queue_audio(pcm)
                        deferred_audio.clear()
                        if native_ready is not None and not audio_queue.empty():
                            native_ready.set()
                        await audio_queue.join()
                    if native_ready is not None:
                        native_ready.clear()
                    suppress_output = False
                    delegation_turn = False
                    gemini_is_speaking = False
                    mic_activity_active = False
                    mic_cooldown_until = time.time() + MIC_COOLDOWN_S
                    print("✅ turn complete — ab aap bolo")
                    _notify(event_callback, "turn_complete")
                    _notify(event_callback, "listening")
                    input_transcript = ""
                    input_notified = False
                    dictation_turn = False
                    output_transcript = ""

            await asyncio.sleep(0)

    finally:
        if warm_task:
            warm_task.cancel()
            await asyncio.gather(warm_task, return_exceptions=True)
        if barge_task:
            barge_task.cancel()
            await asyncio.gather(barge_task, return_exceptions=True)
        if fish:
            await fish.close()
        playback_task.cancel()
        await asyncio.gather(playback_task, return_exceptions=True)
        spk.stop_stream()
        spk.close()


# ─────────────────────────────────────────────────────────────────────────────
async def run_session(stop_event=None, event_callback=None, action_callback=None,
                      tool_declarations=None, startup_state=None,
                      standby_timeout=None, standby_event=None,
                      system_prompt=None, voice_output=DEFAULT_VOICE_OUTPUT):
    """Single session: connect → run both coroutines → return on error."""
    client = create_live_client()

    tools = None
    model = VOICE_MODEL
    is_38_live = model.removeprefix("models/") == "gemini-3.8-live"
    tool_behavior = types.Behavior.BLOCKING if is_38_live else None
    direct_tools = bool(tool_declarations and action_callback)
    if direct_tools:
        declarations = []
        for spec in tool_declarations:
            declarations.append(types.FunctionDeclaration(
                name=spec.get("name"),
                behavior=tool_behavior,
                description=spec.get("description"),
                parameters_json_schema=spec.get("parameters") or {
                    "type": "object", "properties": {}
                },
            ))
        tools = [types.Tool(function_declarations=declarations)]
    elif action_callback:
        tools = [types.Tool(function_declarations=[types.FunctionDeclaration(
            name="execute_vesper_action",
            behavior=tool_behavior,
            description=(
                "Execute a desktop/app/file/browser/search/connected-service action through "
                "Vesper's existing backend. Use this for actions, not ordinary conversation. "
                "Normalize Hindi/Hinglish verbs into concise English action wording when useful."
            ),
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "request": {
                        "type": "string",
                        "description": (
                            "The complete actionable request, optionally normalized into clear "
                            "English command wording without losing any parameter."
                        ),
                    }
                },
                "required": ["request"],
                "additionalProperties": False,
            },
        )])]

    voice_prompt = AOEDE_SYSTEM_PROMPT if voice_output == "gemini" else SYSTEM_PROMPT
    config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=GEMINI_VOICE),
            ),
        ) if voice_output == "gemini" else None,
        tools=tools,
        system_instruction=types.Content(
            parts=[types.Part(text=system_prompt or voice_prompt)]
        ),
        # ── Manual VAD: we control turn boundaries explicitly (more reliable) ──
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                disabled=True,
            )
        ),
        # ── Debug: show what Gemini thinks you said ──
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
    )

    if model.removeprefix("models/") == "gemini-3.1-flash-live-preview":
        config.thinking_config = types.ThinkingConfig(thinking_level="MINIMAL")
    print(f"\n🔗 Connecting to {model}…")
    _notify(event_callback, "connecting", model=model)
    async with client.aio.live.connect(model=model, config=config) as session:
        ready = (startup_state or {}).get("visual_ready")
        if ready and not startup_state.get("sent"):
            deadline = time.monotonic() + 34
            while not ready.is_set() and time.monotonic() < deadline:
                if stop_event and stop_event.is_set():
                    return
                await asyncio.sleep(.025)
        print("✅ Connected!\n")
        _notify(event_callback, "connected", model=model)
        barge_event = asyncio.Event()
        fish_warm_event = asyncio.Event() if voice_output == "fish" else None
        send_task = asyncio.create_task(
            listen_and_send(session, stop_event, event_callback,
                            standby_timeout, standby_event, barge_event, fish_warm_event,
                            native_audio=voice_output == "gemini"))
        receive_task = asyncio.create_task(
            receive_and_play(session, stop_event, event_callback,
                             action_callback, direct_tools, barge_event, fish_warm_event,
                             voice_output))
        screen_task = asyncio.create_task(
            send_screen_video(session, stop_event, event_callback,
                              native_audio=voice_output == "gemini"))
        tasks = {send_task, receive_task, screen_task}
        if startup_state is not None and not startup_state.get("sent", False):
            _notify(event_callback, "startup_greeting")
            await session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text=(
                    _build_startup_prompt(startup_state, voice_output)
                ))]),
                turn_complete=True,
            )
            # Mark it only after the request was accepted. If the socket drops
            # during startup, the reconnect loop gets another chance to greet.
            startup_state["sent"] = True
        try:
            while not (stop_event and stop_event.is_set()):
                done, _pending = await asyncio.wait(
                    tasks, timeout=0.1, return_when=asyncio.FIRST_COMPLETED)
                if done:
                    for task in done:
                        exc = task.exception()
                        if exc:
                            raise exc
                    break
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


# ─────────────────────────────────────────────────────────────────────────────
async def main(stop_event=None, event_callback=None, action_callback=None,
               tool_declarations=None, standby_timeout=None, standby_event=None,
               startup_state=None, system_prompt=None, voice_output=DEFAULT_VOICE_OUTPUT):
    """Reconnect loop — WebSocket crash pe automatically dobara connect karo."""
    global gemini_is_speaking, last_audio_recv_time, mic_cooldown_until

    while not (stop_event and stop_event.is_set()):
        try:
            await run_session(stop_event, event_callback, action_callback,
                              tool_declarations, startup_state,
                              standby_timeout, standby_event, system_prompt, voice_output)
        except Exception as e:
            auth_error = _authorization_error(e)
            message = auth_error or str(e)
            terminal = bool(auth_error) or isinstance(e, MicrophoneUnavailable)
            print(f"❌ Connection dropped: {message}")
            _notify(event_callback, "error", message=message, terminal=terminal)
            if terminal:
                break

        if stop_event and stop_event.is_set():
            break

        print("🔄 2 second mein reconnect ho raha hai…")
        # Reset state before reconnecting
        gemini_is_speaking   = False
        last_audio_recv_time = 0.0
        mic_cooldown_until   = 0.0
        for _ in range(20):
            if stop_event and stop_event.is_set():
                break
            await asyncio.sleep(0.1)

    _notify(event_callback, "stopped")


# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n👋 Vesper band kiya. Bye!")
    finally:
        pa.terminate()
