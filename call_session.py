"""
Vesper Cellular Call - Gemini Live Session Manager
Coordinates real-time bidirectional AI voice conversation over active cellular calls.
"""

import asyncio
import os
import sys
import logging
import base64
import traceback
from typing import Optional, Callable

# Ensure Windows terminal UTF-8
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

try:
    from vesper_live import _rms, _decode_audio_payload, RMS_THRESHOLD, MAX_INTERRUPT_RMS
except ImportError:
    def _rms(data):
        if not data:
            return 0
        import audioop
        try:
            return audioop.rms(data, 2)
        except Exception:
            return 0
    def _decode_audio_payload(x):
        if isinstance(x, bytes):
            return x
        if isinstance(x, str):
            return base64.b64decode(x)
        return b""
    RMS_THRESHOLD = 50
    MAX_INTERRUPT_RMS = 50

from call_state import CallState
from call_audio_bridge import CallAudioResampler

logger = logging.getLogger("call_session")

SYSTEM_PROMPT = """You are Vesper, Abhinav's personal AI assistant, currently on a LIVE CELLULAR PHONE CALL.
Speak naturally, warmly, and concisely in Hindi/Hinglish (conversational Indian tone).
Keep responses short and snappy — this is a real phone call, not an essay.
If an opening message was provided, deliver it naturally first.
Listen to the caller and reply to what they say.
If they ask for Abhinav, let them know Abhinav asked you to connect with them, or take a message for him.
Handle natural conversational interruptions gracefully."""


class CallGeminiSession:
    """Manages Gemini Live bidirectional voice session specifically for a cellular phone call."""

    def __init__(
        self,
        on_audio_output: Optional[Callable[[bytes], None]] = None,
        on_transcript: Optional[Callable[[str, bool], None]] = None,
        on_state_change: Optional[Callable[[str], None]] = None,
        contact_name: Optional[str] = None,
    ):
        self.contact_name = contact_name
        self.on_audio_output = on_audio_output
        self.on_transcript = on_transcript
        self.on_state_change = on_state_change

        self._running = False
        self._stopped = False
        self._is_speaking = False
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._session = None
        self._receive_task: Optional[asyncio.Task] = None
        self._output_queue: asyncio.Queue = asyncio.Queue()
        self._output_task: Optional[asyncio.Task] = None
        self._resampler = CallAudioResampler()

    @property
    def is_active(self) -> bool:
        return self._running and not self._stopped

    async def start(self, opening_message: Optional[str] = None):
        if genai is None:
            logger.error("GenAI SDK (google-genai) is not installed.")
            return

        self._loop = asyncio.get_running_loop()
        self._running = True
        self._stopped = False

        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        client = genai.Client(api_key=api_key)

        model = (
            os.environ.get("CALL_GEMINI_MODEL")
            or os.environ.get("GEMINI_LIVE_MODEL")
            or "gemini-2.0-flash-exp"
        )

        config = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Aoede")
                )
            ),
            system_instruction=types.Content(
                parts=[types.Part(text=SYSTEM_PROMPT)]
            ),
            realtime_input_config=types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    disabled=True,
                )
            ),
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
        )

        logger.info(f"Connecting CallGeminiSession to {model}...")
        try:
            async with client.aio.live.connect(model=model, config=config) as session:
                self._session = session
                logger.info("CallGeminiSession connected to Gemini Live!")
                if self.on_state_change:
                    self.on_state_change(CallState.AI_ACTIVE.name)

                self._receive_task = asyncio.create_task(self._receive_loop(session))
                self._output_task = asyncio.create_task(self._process_output_queue())

                # If an opening message exists, prompt Gemini to deliver it immediately
                if opening_message:
                    prompt = (
                        f"[SYSTEM] The cellular phone call has just connected with {self.contact_name or 'the caller'}. "
                        f"Greet them and say this message naturally in Hindi/Hinglish right now: \"{opening_message}\""
                    )
                    await session.send_client_content(
                        turns=types.Content(role="user", parts=[types.Part(text=prompt)]),
                        turn_complete=True,
                    )

                # Keep session alive until stopped
                while self._running and not self._stopped:
                    await asyncio.sleep(0.1)

        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.error(f"CallGeminiSession connection error: {exc}")
        finally:
            await self.stop()

    def feed_audio_sync(self, pcm16_16khz: bytes):
        """Thread-safe entry point for feeding audio chunks from the phone audio bridge."""
        if not self._running or self._stopped:
            return
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self.feed_audio(pcm16_16khz), self._loop)

    async def feed_audio(self, pcm16_16khz: bytes):
        """Processes incoming caller PCM audio and forwards it to Gemini."""
        if not self._running or not self._session or self._stopped:
            return

        rms_val = _rms(pcm16_16khz)

        # Barge-in / interruption handling
        if self._is_speaking and rms_val > MAX_INTERRUPT_RMS:
            logger.info("Barge-in: Caller interrupted Vesper! Flushing queued speech.")
            self._is_speaking = False
            # Drain output queue
            while not self._output_queue.empty():
                try:
                    self._output_queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
            if self.on_state_change:
                self.on_state_change(CallState.INTERRUPTED.name)

        if rms_val > RMS_THRESHOLD:
            if self.on_state_change and not self._is_speaking:
                self.on_state_change(CallState.CALLER_SPEAKING.name)

        try:
            await self._session.send_realtime_input(
                audio=types.Blob(data=pcm16_16khz, mime_type="audio/pcm;rate=16000")
            )
        except Exception as e:
            logger.warning(f"Error sending audio to Gemini Live: {e}")

    async def _receive_loop(self, session):
        """Reads audio chunks and transcription events from Gemini Live."""
        try:
            async for response in session.receive():
                if not self._running or self._stopped:
                    break

                sc = response.server_content
                if sc is not None:
                    # Check for Gemini's own interruption signal
                    if getattr(sc, "interrupted", False):
                        self._is_speaking = False
                        while not self._output_queue.empty():
                            try:
                                self._output_queue.get_nowait()
                            except asyncio.QueueEmpty:
                                break
                        if self.on_state_change:
                            self.on_state_change(CallState.INTERRUPTED.name)

                    model_turn = getattr(sc, "model_turn", None)
                    if model_turn is not None:
                        for part in getattr(model_turn, "parts", []):
                            inline_data = getattr(part, "inline_data", None)
                            if inline_data is not None:
                                raw_pcm = _decode_audio_payload(inline_data.data)
                                if raw_pcm:
                                    if not self._is_speaking:
                                        self._is_speaking = True
                                        if self.on_state_change:
                                            self.on_state_change(CallState.AI_SPEAKING.name)
                                    await self._output_queue.put(raw_pcm)

                            text = getattr(part, "text", "")
                            if text and self.on_transcript:
                                self.on_transcript(text, False)

                    if getattr(sc, "turn_complete", False):
                        self._is_speaking = False
                        if self.on_state_change:
                            self.on_state_change(CallState.AI_ACTIVE.name)

                # Tool Calls
                tool_call = getattr(response, "tool_call", None)
                if tool_call is not None:
                    function_calls = getattr(tool_call, "function_calls", [])
                    responses = []
                    for call in function_calls:
                        call_id = getattr(call, "id", "")
                        name = getattr(call, "name", "")
                        logger.info(f"Call Live Tool invoked: {name} ({call_id})")
                        if name == "end_call":
                            await self.stop()
                            res = {"status": "call_ended"}
                        else:
                            res = {"status": "ok"}
                        responses.append(types.FunctionResponse(
                            id=call_id,
                            name=name,
                            response=res,
                        ))
                    if responses:
                        await session.send_tool_response(function_responses=responses)

        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.error(f"Call session receive error: {e}")

    async def _process_output_queue(self):
        """Dequeues audio chunks from Gemini and delivers them to the phone bridge."""
        while self._running and not self._stopped:
            try:
                chunk = await self._output_queue.get()
                if self.on_audio_output:
                    self.on_audio_output(chunk)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error outputting audio to phone: {e}")

    async def stop(self):
        if self._stopped:
            return
        self._stopped = True
        self._running = False
        if self._output_task and not self._output_task.done():
            self._output_task.cancel()
        if self._receive_task and not self._receive_task.done():
            self._receive_task.cancel()
        if self.on_state_change:
            self.on_state_change(CallState.ENDED.name)
        logger.info("CallGeminiSession stopped.")

    def stop_sync(self):
        """Thread-safe stopping mechanism."""
        self._stopped = True
        self._running = False
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self.stop(), self._loop)
        elif self.on_state_change:
            self.on_state_change(CallState.ENDED.name)
