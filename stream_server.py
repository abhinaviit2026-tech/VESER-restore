#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════════╗
║  JARVIS Stream Server  —  Real-Time Screen Streaming Engine (v2)     ║
║  Primary:  WebSocket binary JPEG push  (lowest latency, ~50-60 FPS)  ║
║  Fallback: MJPEG over HTTP             (15-30 FPS, WebView-friendly) ║
║  Optional: WebRTC via aiortc           (if installed)                ║
║  Controls: Mouse + Keyboard via HTTP                                 ║
║  Owner: Abhinav Singh Chauhan | Hedremo Corporation                  ║
╚══════════════════════════════════════════════════════════════════════╝

Install (minimum):
    pip install aiohttp aiohttp-cors mss Pillow pyautogui numpy

Optional (better video, not required):
    pip install aiortc av

Optional (faster JPEG encoding, recommended):
    pip install opencv-python-headless numpy

Run:
    python stream_server.py
"""

import asyncio
from collections import OrderedDict
from contextlib import suppress
import json
import logging
import time
import threading
import io
import os
import hmac
import fractions
import struct
from pathlib import Path
from typing import Optional

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().with_name(".env"), override=True)
except ImportError:
    pass

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [stream] %(message)s",
    datefmt="%H:%M:%S"
)
log = logging.getLogger("stream")

# ── Imports ───────────────────────────────────────────────────────────────────
try:
    from aiohttp import web, WSMsgType
    import aiohttp_cors
    AIOHTTP_OK = True
except ImportError:
    AIOHTTP_OK = False
    log.error("pip install aiohttp aiohttp-cors")

try:
    from aiortc import RTCPeerConnection, RTCSessionDescription, VideoStreamTrack
    import av
    WEBRTC_OK = True
    log.info("WebRTC (aiortc) available ✓")
except ImportError:
    WEBRTC_OK = False
    log.info("aiortc not installed — WebRTC disabled (WebSocket/MJPEG still work)")

try:
    import mss
    MSS_OK = True
except ImportError:
    MSS_OK = False

try:
    from PIL import Image
    PIL_OK = True
except ImportError:
    PIL_OK = False

try:
    import pyautogui
    pyautogui.FAILSAFE = False
    # PyAutoGUI sleeps for 100 ms after every call by default. That pause is
    # useful for scripts, but makes direct-manipulation remote input unusable.
    pyautogui.PAUSE = 0
    pyautogui.MINIMUM_DURATION = 0
    PYAUTO_OK = True
except ImportError:
    PYAUTO_OK = False

try:
    import numpy as np
    NP_OK = True
except ImportError:
    NP_OK = False

try:
    import cv2
    CV2_OK = True
except ImportError:
    CV2_OK = False

# ── Config ────────────────────────────────────────────────────────────────────
CONFIG = {
    # 8765 is reserved for the shared VESER Cursor/assistant bridge.
    "PORT":          int(os.environ.get("JARVIS_STREAM_PORT", "8766")),
    "TARGET_FPS":    60,      # capture loop target (uncapped if 0)
    "STREAM_WIDTH":  1280,
    "STREAM_HEIGHT": 720,
    "JPEG_QUALITY":  55,
    "ADAPTIVE":      True,    # auto-adjust quality based on client ack lag
}

PROTOCOL_VERSION = 3
FRAME_MAGIC = b"JRV3"
FRAME_HEADER = struct.Struct("!4sQQHHBI")
MIN_JPEG_QUALITY = 28
MAX_WS_IN_FLIGHT = 3
ACK_TIMEOUT_SECONDS = 0.75

# Manual quality is the ceiling. Adaptive mode may temporarily lower the
# encoder quality and will recover slowly when the client pipeline is healthy.
_quality_ceiling = CONFIG["JPEG_QUALITY"]
_last_quality_change = 0.0
_config_revision = 0

# ── Auth ──────────────────────────────────────────────────────────────────────
# Must match the token used by jarvis_server.py and the Android app.
# Override at launch with the JARVIS_TOKEN environment variable.
AUTH_TOKEN = os.environ.get("JARVIS_TOKEN", "")


def _token_ok(request) -> bool:
    supplied = request.headers.get("X-Jarvis-Token", "")
    if not supplied:
        return False
    if hmac.compare_digest(supplied, AUTH_TOKEN):
        return True
    try:
        devices = json.loads((Path(__file__).resolve().parent / "data" / "flagship" / "devices.json").read_text(encoding="utf-8")).get("devices", {})
        return any(hmac.compare_digest(supplied, item.get("token", "")) for item in devices.values())
    except (OSError, ValueError, TypeError):
        return False

# ─────────────────────────────────────────────────────────────────────────────
#  S C R E E N   C A P T U R E   E N G I N E
# ─────────────────────────────────────────────────────────────────────────────

class ScreenEngine:
    """High-performance screen capture — mss (fast, ~60fps capable)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._latest_jpeg: Optional[bytes] = None
        self._latest_capture_ns = 0
        self._latest_rgb = None
        self._frame_seq = 0
        self._screen_w = 1920
        self._screen_h = 1080
        self._running = False
        self._capture_fps = 0.0
        self._frame_count = 0
        self._fps_time = time.time()
        self._encode_ms = 0.0

    def start(self):
        self._running = True
        threading.Thread(target=self._capture_loop, daemon=True).start()
        log.info("Screen engine started ✓")

    def stop(self):
        self._running = False

    def _capture_loop(self):
        if not (MSS_OK and (PIL_OK or (CV2_OK and NP_OK))):
            if PYAUTO_OK and PIL_OK:
                self._capture_loop_pyauto()
            else:
                log.error("Need 'mss' + 'Pillow' (or pyautogui + Pillow) for capture.")
            return

        with mss.mss() as sct:
            monitor = sct.monitors[1]
            self._screen_w = monitor["width"]
            self._screen_h = monitor["height"]
            while self._running:
                try:
                    t0 = time.time()
                    img = sct.grab(monitor)
                    self._process_frame(img, time.perf_counter_ns())
                    self._frame_count += 1
                    now = time.time()
                    if now - self._fps_time >= 1.0:
                        self._capture_fps = self._frame_count / (now - self._fps_time)
                        self._frame_count = 0
                        self._fps_time = now

                    target = CONFIG["TARGET_FPS"]
                    if target > 0:
                        sleep_left = (1.0 / target) - (time.time() - t0)
                        if sleep_left > 0:
                            time.sleep(sleep_left)
                except Exception as e:
                    log.error(f"Capture: {e}")
                    time.sleep(0.1)

    def _process_frame(self, img, captured_ns: int):
        encode_started = time.perf_counter()
        try:
            sw, sh = CONFIG["STREAM_WIDTH"], CONFIG["STREAM_HEIGHT"]
            rgb_frame = None
            if CV2_OK and NP_OK:
                frame = np.asarray(img)
                if (img.width, img.height) != (sw, sh):
                    frame = cv2.resize(frame, (sw, sh), interpolation=cv2.INTER_LINEAR)
                encoded_ok, encoded = cv2.imencode(
                    ".jpg",
                    frame,
                    [cv2.IMWRITE_JPEG_QUALITY, int(CONFIG["JPEG_QUALITY"])],
                )
                if not encoded_ok:
                    raise RuntimeError("OpenCV JPEG encoding failed")
                jpeg_bytes = encoded.tobytes()
                if WEBRTC_OK:
                    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2RGB)
            else:
                pil = Image.frombytes("RGB", img.size, img.bgra, "raw", "BGRX")
                if pil.size != (sw, sh):
                    pil = pil.resize((sw, sh), Image.BILINEAR)
                buf = io.BytesIO()
                pil.save(buf, "JPEG", quality=CONFIG["JPEG_QUALITY"], optimize=False)
                jpeg_bytes = buf.getvalue()
                if WEBRTC_OK and NP_OK:
                    rgb_frame = np.array(pil)
            with self._lock:
                self._latest_jpeg = jpeg_bytes
                self._latest_capture_ns = captured_ns
                self._frame_seq += 1
                self._encode_ms = (time.perf_counter() - encode_started) * 1000.0
                if rgb_frame is not None:
                    self._latest_rgb = rgb_frame
        except Exception as e:
            log.debug(f"Process frame: {e}")

    def _capture_loop_pyauto(self):
        while self._running:
            try:
                t0 = time.time()
                screenshot = pyautogui.screenshot()
                captured_ns = time.perf_counter_ns()
                self._screen_w, self._screen_h = screenshot.size
                sw, sh = CONFIG["STREAM_WIDTH"], CONFIG["STREAM_HEIGHT"]
                screenshot = screenshot.resize((sw, sh), Image.BILINEAR)
                buf = io.BytesIO()
                screenshot.save(buf, "JPEG", quality=CONFIG["JPEG_QUALITY"])
                with self._lock:
                    self._latest_jpeg = buf.getvalue()
                    self._latest_capture_ns = captured_ns
                    self._frame_seq += 1
                self._frame_count += 1
                now = time.time()
                if now - self._fps_time >= 1.0:
                    self._capture_fps = self._frame_count / (now - self._fps_time)
                    self._frame_count = 0
                    self._fps_time = now
                target = CONFIG["TARGET_FPS"]
                if target > 0:
                    sleep_left = (1.0 / target) - (time.time() - t0)
                    if sleep_left > 0:
                        time.sleep(sleep_left)
            except Exception as e:
                log.error(f"Pyauto capture: {e}")
                time.sleep(0.1)

    def get_jpeg(self):
        with self._lock:
            return self._latest_jpeg, self._frame_seq, self._latest_capture_ns

    def get_rgb_array(self):
        with self._lock:
            return self._latest_rgb

    @property
    def fps(self):
        return self._capture_fps

    @property
    def encode_ms(self):
        return self._encode_ms

    @property
    def screen_size(self):
        return (self._screen_w, self._screen_h)


def pack_stream_frame(jpeg: bytes, seq: int, captured_ns: int) -> bytes:
    """Wrap a JPEG in the v3 frame envelope while keeping legacy WS optional."""
    width = max(1, min(65535, int(CONFIG["STREAM_WIDTH"])))
    height = max(1, min(65535, int(CONFIG["STREAM_HEIGHT"])))
    quality = max(0, min(100, int(CONFIG["JPEG_QUALITY"])))
    header = FRAME_HEADER.pack(
        FRAME_MAGIC,
        int(seq),
        int(captured_ns),
        width,
        height,
        quality,
        len(jpeg),
    )
    return header + jpeg


def _ewma(previous: float, sample: float, weight: float = 0.2) -> float:
    return sample if previous <= 0 else ((1.0 - weight) * previous) + (weight * sample)


def _adjust_encoder_quality(delta: int, reason: str, now: Optional[float] = None):
    global _last_quality_change
    if not CONFIG["ADAPTIVE"] or delta == 0:
        return

    now = time.monotonic() if now is None else now
    minimum_interval = 0.7 if delta < 0 else 2.0
    if now - _last_quality_change < minimum_interval:
        return

    current = int(CONFIG["JPEG_QUALITY"])
    target = max(MIN_JPEG_QUALITY, min(int(_quality_ceiling), current + delta))
    if target == current:
        return

    CONFIG["JPEG_QUALITY"] = target
    _last_quality_change = now
    log.info(f"Adaptive: {reason} -> JPEG quality {target}")


class ClientFlowState:
    """Bounded per-client flow control; a slow decoder never builds a frame queue."""

    def __init__(self, protocol_version: int, max_inflight: int):
        self.protocol_version = protocol_version
        self.max_inflight = 1 if protocol_version < PROTOCOL_VERSION else max(
            1, min(MAX_WS_IN_FLIGHT, max_inflight)
        )
        self.config_revision = _config_revision
        self.max_fps = float(max(5, int(CONFIG["TARGET_FPS"])))
        self.send_fps = self.max_fps
        self.inflight = OrderedDict()
        self.last_seq_sent = -1
        self.last_send_at = 0.0
        self.last_adapt_at = 0.0
        self.last_stats_at = time.monotonic()
        self.last_stats_sent_total = 0
        self.sent_total = 0
        self.acked_total = 0
        self.rendered_total = 0
        self.client_dropped = 0
        self.ack_timeouts = 0
        self.source_frames_skipped = 0
        self.rtt_ms = 0.0
        self.decode_ms = 0.0
        self.pipeline_ms = 0.0

    def sync_config(self):
        if self.config_revision == _config_revision:
            self.max_fps = float(max(5, int(CONFIG["TARGET_FPS"])))
            self.send_fps = min(self.send_fps, self.max_fps)
            return

        self.config_revision = _config_revision
        self.max_fps = float(max(5, int(CONFIG["TARGET_FPS"])))
        self.send_fps = self.max_fps

    def can_send(self, seq: int, now: float) -> bool:
        self.sync_config()
        if seq == self.last_seq_sent or len(self.inflight) >= self.max_inflight:
            return False
        interval = 1.0 / max(5.0, self.send_fps)
        return now - self.last_send_at >= interval

    def record_sent(self, seq: int, now: float):
        if self.last_seq_sent >= 0 and seq > self.last_seq_sent + 1:
            self.source_frames_skipped += seq - self.last_seq_sent - 1
        self.last_seq_sent = seq
        self.last_send_at = now
        self.inflight[seq] = now
        self.sent_total += 1

    def expire_stale(self, now: float):
        expired = []
        for seq, sent_at in self.inflight.items():
            if now - sent_at <= ACK_TIMEOUT_SECONDS:
                break
            expired.append(seq)
        for seq in expired:
            self.inflight.pop(seq, None)
            self.ack_timeouts += 1
        if expired:
            self._adapt(now, dropped=True)

    def acknowledge(
        self,
        seq: Optional[int],
        now: float,
        decode_ms: float = 0.0,
        pipeline_ms: float = 0.0,
        dropped: bool = False,
    ) -> Optional[float]:
        if not self.inflight:
            return None

        if seq is None:
            _, sent_at = self.inflight.popitem(last=False)
        else:
            sent_at = self.inflight.pop(seq, None)
            if sent_at is None:
                return None

        rtt_ms = max(0.0, (now - sent_at) * 1000.0)
        self.rtt_ms = _ewma(self.rtt_ms, rtt_ms)
        if decode_ms > 0:
            self.decode_ms = _ewma(self.decode_ms, decode_ms)
        if pipeline_ms > 0:
            self.pipeline_ms = _ewma(self.pipeline_ms, pipeline_ms)
        self.acked_total += 1
        if dropped:
            self.client_dropped += 1
        else:
            self.rendered_total += 1
        self._adapt(now, dropped=dropped)
        return rtt_ms

    def _adapt(self, now: float, dropped: bool):
        if not CONFIG["ADAPTIVE"]:
            self.send_fps = self.max_fps
            return

        overloaded = (
            dropped
            or self.rtt_ms > 115.0
            or self.pipeline_ms > 55.0
            or self.decode_ms > 30.0
        )
        pressured = self.rtt_ms > 70.0 or self.pipeline_ms > 35.0 or self.decode_ms > 20.0
        healthy = (
            self.rtt_ms > 0
            and self.rtt_ms < 38.0
            and self.pipeline_ms < 24.0
            and self.decode_ms < 15.0
        )

        if overloaded and now - self.last_adapt_at >= 0.6:
            self.send_fps = max(12.0, self.send_fps * 0.80)
            self.last_adapt_at = now
            _adjust_encoder_quality(-5, f"client pipeline {self.rtt_ms:.0f} ms", now)
        elif pressured and now - self.last_adapt_at >= 1.0:
            self.send_fps = max(15.0, self.send_fps - 4.0)
            self.last_adapt_at = now
            _adjust_encoder_quality(-2, f"client pressure {self.rtt_ms:.0f} ms", now)
        elif healthy and now - self.last_adapt_at >= 2.0:
            self.send_fps = min(self.max_fps, self.send_fps + 3.0)
            self.last_adapt_at = now
            _adjust_encoder_quality(2, "healthy client pipeline", now)

    def stats_payload(self, now: float) -> dict:
        elapsed = max(0.001, now - self.last_stats_at)
        sent_delta = self.sent_total - self.last_stats_sent_total
        wire_fps = sent_delta / elapsed
        self.last_stats_at = now
        self.last_stats_sent_total = self.sent_total
        return {
            "type": "stream_stats",
            "protocol": self.protocol_version,
            "rtt_ms": round(self.rtt_ms, 1),
            "decode_ms": round(self.decode_ms, 1),
            "pipeline_ms": round(self.pipeline_ms, 1),
            "wire_fps": round(wire_fps, 1),
            "target_fps": round(self.send_fps, 1),
            "capture_fps": round(screen_engine.fps, 1),
            "encode_ms": round(screen_engine.encode_ms, 1),
            "quality": int(CONFIG["JPEG_QUALITY"]),
            "width": int(CONFIG["STREAM_WIDTH"]),
            "height": int(CONFIG["STREAM_HEIGHT"]),
            "inflight": len(self.inflight),
            "rendered": self.rendered_total,
            "client_dropped": self.client_dropped,
            "ack_timeouts": self.ack_timeouts,
        }


# ─────────────────────────────────────────────────────────────────────────────
#  W E B R T C   V I D E O   T R A C K   (optional)
# ─────────────────────────────────────────────────────────────────────────────

if WEBRTC_OK:
    class ScreenVideoTrack(VideoStreamTrack):
        kind = "video"

        def __init__(self, engine: ScreenEngine):
            super().__init__()
            self._engine = engine
            self._time_base = fractions.Fraction(1, 60)

        async def recv(self):
            pts, time_base = await self.next_timestamp()
            rgb = self._engine.get_rgb_array()
            if rgb is None or not NP_OK:
                rgb = np.zeros(
                    (CONFIG["STREAM_HEIGHT"], CONFIG["STREAM_WIDTH"], 3),
                    dtype=np.uint8
                )
            frame = av.VideoFrame.from_ndarray(rgb, format="rgb24")
            frame.pts = pts
            frame.time_base = time_base
            return frame


# ─────────────────────────────────────────────────────────────────────────────
#  H T T P   /   W E B S O C K E T   S E R V E R
# ─────────────────────────────────────────────────────────────────────────────

screen_engine = ScreenEngine()
peer_connections = set()
active_ws = set()


@web.middleware
async def auth_middleware(request, handler):
    """Reject any HTTP/WS-upgrade request without the correct X-Jarvis-Token."""
    if request.method == "OPTIONS":          # let CORS preflight through
        return await handler(request)
    if not _token_ok(request):
        log.warning(f"[AUTH] rejected {request.path} (bad/missing token)")
        return web.json_response({"error": "unauthorized"}, status=401)
    return await handler(request)


async def handle_ping(request):
    return web.json_response({
        "status": "ok",
        "protocol": PROTOCOL_VERSION,
        "webrtc": WEBRTC_OK,
        "fps": round(screen_engine.fps, 1),
        "encode_ms": round(screen_engine.encode_ms, 1),
        "resolution": f"{CONFIG['STREAM_WIDTH']}x{CONFIG['STREAM_HEIGHT']}",
        "screen": f"{screen_engine.screen_size[0]}x{screen_engine.screen_size[1]}",
        "quality": CONFIG["JPEG_QUALITY"],
        "clients": len(active_ws)
    })


# ── WebSocket: primary low-latency stream ───────────────────────────────────

async def handle_ws_stream(request):
    """
    Binary WebSocket stream with a bounded number of frames in flight.

    Protocol v3 clients receive a small metadata header and ACK by sequence
    after display. Legacy clients continue to receive raw JPEG and use "ack".
    In either mode, the server jumps to the newest capture after congestion.
    """
    if not _token_ok(request):               # belt-and-braces (middleware also guards this)
        log.warning("[AUTH] rejected /stream/ws (bad/missing token)")
        return web.json_response({"error": "unauthorized"}, status=401)

    try:
        requested_protocol = int(request.query.get("protocol", "2"))
    except (TypeError, ValueError):
        requested_protocol = 2
    protocol_version = PROTOCOL_VERSION if requested_protocol >= PROTOCOL_VERSION else 2
    try:
        requested_inflight = int(request.query.get("max_inflight", "2"))
    except (TypeError, ValueError):
        requested_inflight = 2

    flow = ClientFlowState(protocol_version, requested_inflight)
    ws = web.WebSocketResponse(
        max_msg_size=10 * 1024 * 1024,
        heartbeat=15,
        compress=False,
    )
    await ws.prepare(request)
    active_ws.add(ws)
    log.info(
        f"WS client connected. protocol={protocol_version} "
        f"window={flow.max_inflight} total={len(active_ws)}"
    )

    send_lock = asyncio.Lock()
    last_stats_push = 0.0

    async def sender():
        while not ws.closed:
            now = time.monotonic()
            flow.expire_stale(now)
            jpeg, seq, captured_ns = screen_engine.get_jpeg()
            if jpeg is not None and flow.can_send(seq, now):
                try:
                    payload = (
                        pack_stream_frame(jpeg, seq, captured_ns)
                        if protocol_version >= PROTOCOL_VERSION
                        else jpeg
                    )
                    async with send_lock:
                        await ws.send_bytes(payload)
                    flow.record_sent(seq, time.monotonic())
                except Exception:
                    break
            await asyncio.sleep(0.001)

    sender_task = asyncio.create_task(sender())

    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                if msg.data == "ack":
                    flow.acknowledge(None, time.monotonic())
                elif msg.data.startswith("{"):
                    try:
                        data = json.loads(msg.data)
                        now = time.monotonic()
                        if data.get("type") == "frame_ack":
                            flow.acknowledge(
                                int(data.get("seq", -1)),
                                now,
                                max(0.0, float(data.get("decode_ms", 0.0))),
                                max(0.0, float(data.get("pipeline_ms", 0.0))),
                                bool(data.get("dropped", False)),
                            )
                            if now - last_stats_push >= 0.5:
                                last_stats_push = now
                                async with send_lock:
                                    await ws.send_json(flow.stats_payload(now))
                        elif data.get("kind") in ("mouse", "keyboard"):
                            control_started = time.perf_counter()
                            result = await _handle_control_json(data)
                            control_id = data.get("control_id")
                            if control_id is not None:
                                async with send_lock:
                                    await ws.send_json({
                                        "type": "control_ack",
                                        "control_id": control_id,
                                        "action": data.get("action", ""),
                                        "server_ms": round(
                                            (time.perf_counter() - control_started) * 1000.0,
                                            1,
                                        ),
                                        "ok": "error" not in result,
                                    })
                    except Exception as e:
                        log.debug(f"ws control: {e}")
            elif msg.type == WSMsgType.ERROR:
                break
    finally:
        sender_task.cancel()
        with suppress(asyncio.CancelledError):
            await sender_task
        active_ws.discard(ws)
        log.info(f"WS client disconnected. total={len(active_ws)}")

    return ws


async def _handle_control_json(data: dict):
    """Allow mouse/keyboard control over the same WS for minimal latency."""
    kind = data.get("kind")
    if kind == "mouse":
        return await _do_mouse(data)
    elif kind == "keyboard":
        return await _do_keyboard(data)
    return {"error": "unsupported control kind"}


# ── MJPEG fallback (HTTP multipart) ─────────────────────────────────────────

async def handle_mjpeg_stream(request):
    response = web.StreamResponse()
    response.content_type = "multipart/x-mixed-replace; boundary=jarvisframe"
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Accel-Buffering"] = "no"
    response.headers["Access-Control-Allow-Origin"] = "*"
    await response.prepare(request)

    last_seq = -1
    try:
        while True:
            jpeg, seq, _ = screen_engine.get_jpeg()
            if jpeg is not None and seq != last_seq:
                try:
                    await response.write(
                        b"--jarvisframe\r\n"
                        b"Content-Type: image/jpeg\r\n"
                        b"Content-Length: " + str(len(jpeg)).encode() + b"\r\n"
                        b"\r\n" + jpeg + b"\r\n"
                    )
                    last_seq = seq
                except Exception:
                    break
            await asyncio.sleep(0.005)
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    finally:
        log.info("MJPEG client disconnected")

    return response


async def handle_snapshot(request):
    jpeg, _, _ = screen_engine.get_jpeg()
    if jpeg:
        import base64
        b64 = base64.b64encode(jpeg).decode()
        return web.json_response({"image": b64, "format": "jpeg"})
    return web.json_response({"error": "No frame available"}, status=503)


# ── WebRTC signaling (optional) ─────────────────────────────────────────────

async def handle_webrtc_offer(request):
    if not WEBRTC_OK:
        return web.json_response({"error": "WebRTC not available on server"}, status=503)

    params = await request.json()
    offer = RTCSessionDescription(sdp=params["sdp"], type=params["type"])

    pc = RTCPeerConnection()
    peer_connections.add(pc)

    @pc.on("connectionstatechange")
    async def on_state_change():
        log.info(f"WebRTC state: {pc.connectionState}")
        if pc.connectionState in ("failed", "closed"):
            await pc.close()
            peer_connections.discard(pc)

    pc.addTrack(ScreenVideoTrack(screen_engine))

    await pc.setRemoteDescription(offer)
    answer = await pc.createAnswer()
    await pc.setLocalDescription(answer)

    return web.json_response({
        "sdp": pc.localDescription.sdp,
        "type": pc.localDescription.type
    })


# ── Mouse / Keyboard (HTTP) ──────────────────────────────────────────────────

_input_lock = threading.Lock()


def _run_input_action(action, data: dict):
    with _input_lock:
        return action(data)


def _do_mouse_sync(data: dict):
    if not PYAUTO_OK:
        return {"error": "pyautogui not installed"}
    action = data.get("action", "move")
    x = int(data.get("x", 0))
    y = int(data.get("y", 0))

    sw, sh = screen_engine.screen_size
    if data.get("coordinate_space") == "screen":
        sx = max(0, min(sw - 1, x))
        sy = max(0, min(sh - 1, y))
    else:
        sx = int((x / max(1, CONFIG["STREAM_WIDTH"])) * sw)
        sy = int((y / max(1, CONFIG["STREAM_HEIGHT"])) * sh)

    if action == "move":
        pyautogui.moveTo(sx, sy, duration=0)
    elif action == "click":
        pyautogui.click(sx, sy)
    elif action == "right_click":
        pyautogui.rightClick(sx, sy)
    elif action == "double_click":
        pyautogui.doubleClick(sx, sy)
    elif action == "scroll":
        direction = data.get("scroll", "down")
        amount = int(data.get("amount", 3))
        pyautogui.scroll(amount if direction == "up" else -amount)
    elif action == "drag":
        if data.get("coordinate_space") == "screen":
            ex = max(0, min(sw - 1, int(data.get("ex", x))))
            ey = max(0, min(sh - 1, int(data.get("ey", y))))
        else:
            ex = int((data.get("ex", x) / max(1, CONFIG["STREAM_WIDTH"])) * sw)
            ey = int((data.get("ey", y) / max(1, CONFIG["STREAM_HEIGHT"])) * sh)
        pyautogui.dragTo(ex, ey, duration=0.1, button="left")

    return {"status": "ok", "action": action, "x": sx, "y": sy}


async def _do_mouse(data: dict):
    return await asyncio.to_thread(_run_input_action, _do_mouse_sync, data)


def _do_keyboard_sync(data: dict):
    if not PYAUTO_OK:
        return {"error": "pyautogui not installed"}
    action = data.get("action", "type")

    if action == "type":
        text = data.get("text", "")
        pyautogui.typewrite(text, interval=0)
    elif action == "hotkey":
        keys = data.get("keys", [])
        if keys:
            pyautogui.hotkey(*keys)
    elif action == "press":
        key = data.get("text", "")
        if key:
            pyautogui.press(key)

    return {"status": "ok", "action": action}


async def _do_keyboard(data: dict):
    return await asyncio.to_thread(_run_input_action, _do_keyboard_sync, data)


async def handle_mouse(request):
    try:
        data = await request.json()
        result = await _do_mouse(data)
        status = 503 if "error" in result else 200
        return web.json_response(result, status=status)
    except Exception as e:
        return web.json_response({"error": str(e)}, status=500)


async def handle_keyboard(request):
    try:
        data = await request.json()
        result = await _do_keyboard(data)
        status = 503 if "error" in result else 200
        return web.json_response(result, status=status)
    except Exception as e:
        return web.json_response({"error": str(e)}, status=500)


# ── Config / screen info ─────────────────────────────────────────────────────

async def handle_config(request):
    global _quality_ceiling, _config_revision
    try:
        data = await request.json()
        if "quality" in data:
            quality = max(MIN_JPEG_QUALITY, min(90, int(data["quality"])))
            CONFIG["JPEG_QUALITY"] = quality
            _quality_ceiling = quality
        if "fps" in data:
            CONFIG["TARGET_FPS"] = max(5, min(120, int(data["fps"])))
        if "width" in data:
            CONFIG["STREAM_WIDTH"] = max(320, min(3840, int(data["width"])))
        if "height" in data:
            CONFIG["STREAM_HEIGHT"] = max(180, min(2160, int(data["height"])))
        if "adaptive" in data:
            adaptive = data["adaptive"]
            CONFIG["ADAPTIVE"] = (
                adaptive if isinstance(adaptive, bool)
                else str(adaptive).strip().lower() in ("1", "true", "yes", "on")
            )
        _config_revision += 1
        return web.json_response({"status": "ok", "config": CONFIG})
    except Exception as e:
        return web.json_response({"error": str(e)}, status=500)


async def handle_screen_info(request):
    w, h = screen_engine.screen_size
    return web.json_response({
        "width": w,
        "height": h,
        "stream_width": CONFIG["STREAM_WIDTH"],
        "stream_height": CONFIG["STREAM_HEIGHT"],
        "fps": round(screen_engine.fps, 1),
        "encode_ms": round(screen_engine.encode_ms, 1),
        "quality": CONFIG["JPEG_QUALITY"]
    })


# ─────────────────────────────────────────────────────────────────────────────
#  M A I N
# ─────────────────────────────────────────────────────────────────────────────

async def main():
    if not AIOHTTP_OK:
        log.error("aiohttp not installed. Run: pip install aiohttp aiohttp-cors")
        return

    screen_engine.start()
    await asyncio.sleep(0.5)

    app = web.Application(middlewares=[auth_middleware])

    cors = aiohttp_cors.setup(app, defaults={
        "*": aiohttp_cors.ResourceOptions(
            allow_credentials=True,
            expose_headers="*",
            allow_headers="*",
            allow_methods=["GET", "POST", "OPTIONS"]
        )
    })

    routes = [
        ("GET",  "/ping",         handle_ping),
        ("GET",  "/stream/ws",    handle_ws_stream),       # primary low-latency
        ("GET",  "/stream/mjpeg", handle_mjpeg_stream),     # fallback
        ("GET",  "/stream/snap",  handle_snapshot),
        ("POST", "/webrtc/offer", handle_webrtc_offer),     # optional
        ("POST", "/control/mouse",    handle_mouse),
        ("POST", "/control/keyboard", handle_keyboard),
        ("POST", "/config",       handle_config),
        ("GET",  "/screen/info",  handle_screen_info),
    ]

    for method, path, handler in routes:
        if path == "/stream/ws":
            # WebSocket routes can't go through aiohttp_cors the same way
            app.router.add_route(method, path, handler)
            continue
        resource = cors.add(app.router.add_resource(path))
        cors.add(resource.add_route(method, handler))

    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except Exception:
        local_ip = "localhost"

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", CONFIG["PORT"])
    await site.start()

    print("\n" + "=" * 60)
    print("  JARVIS Stream Server v2 — Hedremo Corporation")
    print("=" * 60)
    print(f"\n  Stream URL  ->  http://{local_ip}:{CONFIG['PORT']}")
    print(f"\n  Endpoints:")
    print(f"     GET  /ping              -> status + FPS + client count")
    print(f"     WS   /stream/ws         -> low-latency binary JPEG (PRIMARY)")
    print(f"     GET  /stream/mjpeg      -> MJPEG fallback")
    print(f"     GET  /stream/snap       -> single snapshot")
    print(f"     POST /webrtc/offer      -> WebRTC signaling (if aiortc installed)")
    print(f"     POST /control/mouse     -> mouse control")
    print(f"     POST /control/keyboard  -> keyboard")
    print(f"     POST /config            -> update quality/fps/resolution")
    print(f"     GET  /screen/info       -> resolution info")
    print(f"\n  Resolution: {CONFIG['STREAM_WIDTH']}x{CONFIG['STREAM_HEIGHT']}  Target FPS: {CONFIG['TARGET_FPS']}")
    print(f"  Screen:     {screen_engine.screen_size[0]}x{screen_engine.screen_size[1]}")
    print(f"  WebRTC:     {'available' if WEBRTC_OK else 'not installed (optional)'}")
    print(f"  Adaptive quality: {CONFIG['ADAPTIVE']}")
    print("=" * 60 + "\n")

    try:
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        screen_engine.stop()
        await runner.cleanup()
        for pc in peer_connections:
            await pc.close()


if __name__ == "__main__":
    asyncio.run(main())
