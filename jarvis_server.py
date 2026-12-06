#!/usr/bin/env python3
"""
JARVIS Remote Server v5.2
NEW: Screen streaming, mouse/keyboard control, chat endpoint
"""

import sys, os, threading, logging, base64, io, json, hmac, uuid, time
from pathlib import Path
from flask import Flask, request, jsonify, Response, send_file
from flask_socketio import SocketIO, emit
from werkzeug.serving import WSGIRequestHandler

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().with_name(".env"), override=True)
    load_dotenv(Path(__file__).resolve().with_name(".vesper-api.env"), override=True)
except Exception:
    pass

# Windows services/background launches often inherit cp1252. Keep the status banner from
# crashing the entire phone gateway before port 5000 starts listening.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [server] %(message)s")
log = logging.getLogger("jarvis_server")

# ── Auth ────────────────────────────────────────────────────────────────────
# Shared secret. The Android app must send the SAME value in the
# "X-Jarvis-Token" header on every request, or it gets a 401.
# Override at launch:  set JARVIS_TOKEN=your-secret   (Windows)
#                      export JARVIS_TOKEN=your-secret (Linux/Mac)
AUTH_TOKEN = os.environ.get("JARVIS_TOKEN", "")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("JARVIS_FLASK_SECRET") or os.urandom(32)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")
_communications = None


class SafeRequestHandler(WSGIRequestHandler):
    """Keep single-use OAuth codes out of development-server access logs."""
    def log_request(self, code="-", size="-"):
        if self.path.startswith("/oauth/instagram/callback"):
            requestline = f"{self.command} /oauth/instagram/callback {self.request_version}"
            self.log("info", '"%s" %s %s', requestline, code, size)
            return
        super().log_request(code, size)


def communication_system():
    """Lazy official-API agent store; it never opens a browser or sends on input."""
    global _communications
    if _communications is None:
        from vesper_os.communications import CommunicationSystem
        _communications = CommunicationSystem(Path(__file__).resolve().parent / "runtime")
    return _communications


def is_authorized_token(supplied: str) -> bool:
    if not supplied:
        return False
    valid = bool(AUTH_TOKEN) and hmac.compare_digest(supplied, AUTH_TOKEN)
    if not valid:
        try:
            devices = json.loads((Path(__file__).resolve().parent / "data" / "flagship" / "devices.json").read_text(encoding="utf-8")).get("devices", {})
            valid = any(hmac.compare_digest(supplied, item.get("token", "")) for item in devices.values())
        except Exception:
            valid = False
    return valid


@app.before_request
def _require_token():
    """Require the gateway token or a paired device token."""
    if request.method == "OPTIONS":
        return None
    if request.path == "/pair" or request.path.startswith("/webhooks/") or request.path.startswith("/oauth/instagram/"):
        return None
    if not is_authorized_token(request.headers.get("X-Jarvis-Token", "")):
        log.warning(f"[AUTH] rejected request to {request.path} (bad/missing token)")
        return jsonify({"error": "unauthorized"}), 401
    return None


@app.route("/webhooks/<platform>", methods=["GET", "POST"])
def official_communication_webhook(platform: str):
    """Verified Meta webhook receiver for WhatsApp Business and Instagram.

    Meta verification is intentionally independent of the mobile-control token.
    POST bodies are authenticated with the app secret before acknowledgement.
    """
    if platform not in {"whatsapp", "instagram"}:
        return jsonify({"error": "unknown platform"}), 404
    prefix = "WHATSAPP" if platform == "whatsapp" else "INSTAGRAM"
    verify_token = os.getenv(f"{prefix}_VERIFY_TOKEN", "")
    if request.method == "GET":
        if verify_token and hmac.compare_digest(request.args.get("hub.verify_token", ""), verify_token):
            return request.args.get("hub.challenge", ""), 200
        return jsonify({"error": "verification failed"}), 403
    raw = request.get_data(cache=True)
    app_secret = os.getenv(f"{prefix}_APP_SECRET", "")
    if not communication_system().verify_meta_signature(raw, request.headers.get("X-Hub-Signature-256", ""), app_secret):
        return jsonify({"error": "invalid signature"}), 403
    try:
        payload = request.get_json(force=True)
        if platform == "whatsapp":
            for entry in payload.get("entry", []):
                for change in entry.get("changes", []):
                    value = change.get("value", {})
                    for msg in value.get("messages", []):
                        communication_system().receive_webhook("whatsapp", msg.get("id", ""), msg.get("from", ""), msg.get("text", {}).get("body", ""))
        else:
            for entry in payload.get("entry", []):
                for event in entry.get("messaging", []):
                    communication_system().receive_webhook("instagram", event.get("message", {}).get("mid", ""), str(event.get("sender", {}).get("id", "")), event.get("message", {}).get("text", ""))
    except (TypeError, ValueError, KeyError) as exc:
        log.warning("Rejected %s webhook payload: %s", platform, exc)
        return jsonify({"error": "invalid payload"}), 400
    return jsonify({"ok": True}), 200


@app.route("/oauth/instagram/connect", methods=["GET"])
def instagram_oauth_connect():
    """Start the configured Meta Unified/Login OAuth flow without passwords."""
    try:
        from flask import redirect
        return redirect(communication_system().instagram_authorization_url(), code=302)
    except Exception as exc:
        log.warning("Instagram OAuth start failed: %s", exc)
        return jsonify({"error": "Instagram connection unavailable"}), 400


@app.route("/oauth/instagram/callback", methods=["GET"])
def instagram_oauth_callback():
    """Exchange an OAuth authorization code, discover the account, and store it."""
    if request.args.get("error"):
        return jsonify({"error": "Instagram authorization was declined"}), 400
    try:
        connected = communication_system().complete_instagram_authorization(
            request.args.get("code", ""), request.args.get("state", ""))
        return jsonify({"connected": True, "username": connected["username"]}), 200
    except Exception as exc:
        log.warning("Instagram OAuth callback failed: %s", exc)
        return jsonify({"error": "Instagram authorization failed"}), 400

_vesper_instance = None

class MobileSocialError(RuntimeError):
    pass


def dispatch_to_shared_vesper(command: str) -> str:
    """Send mobile commands to the exact bridge/session used by the Cursor UI."""
    import websocket
    bridge_url = os.environ.get("VESPER_BRIDGE_URL", "ws://127.0.0.1:8765")
    request_id = f"mobile-{uuid.uuid4().hex}"
    ws = websocket.create_connection(bridge_url, timeout=8, http_proxy_host=None)
    try:
        ws.settimeout(130)
        ws.send(json.dumps({
            "type": "text", "id": request_id, "message": command,
            "source": "android_remote"
        }))
        deadline = time.monotonic() + 130
        while time.monotonic() < deadline:
            message = json.loads(ws.recv())
            if message.get("id") != request_id:
                continue
            if message.get("ok") is False:
                if message.get("type") == "mobile_social_result":
                    raise MobileSocialError(message.get("error") or "Messaging action failed")
                raise RuntimeError(message.get("error") or "VESER bridge rejected the command")
            return str(message.get("text") or message.get("reply") or "Done, Sir.")
        raise TimeoutError("VESER bridge timed out")
    finally:
        ws.close()


def dispatch_mobile_social(platform: str, action: str, contact: str, message: str = "", **options) -> dict:
    """Send a structured mobile social request to the shared desktop session."""
    import websocket

    bridge_url = os.environ.get("VESPER_BRIDGE_URL", "ws://127.0.0.1:8765")
    request_id = f"mobile-social-{uuid.uuid4().hex}"
    ws = websocket.create_connection(bridge_url, timeout=8, http_proxy_host=None)
    try:
        ws.settimeout(90)
        ws.send(json.dumps({"type": "mobile_social", "id": request_id,
                            "platform": platform, "action": action,
                            "contact": contact, "message": message, **options}))
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            response = json.loads(ws.recv())
            if response.get("id") == request_id:
                return response
        raise TimeoutError("Desktop messaging timed out")
    finally:
        ws.close()

def get_vesper():
    global _vesper_instance
    if _vesper_instance is None:
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from vesper import vesper as VesperClass
            log.info("Loading vesper…")
            _vesper_instance = VesperClass()
            _vesper_instance.screen.start()
            _vesper_instance.live.start()
            log.info("vesper instance ready ✓")
        except ImportError as e:
            log.warning(f"Could not import vesper.py: {e} — MOCK mode")
    return _vesper_instance

def dispatch_command(command: str) -> str:
    # Primary path: this bridge broadcasts the mobile command/result into the Cursor UI and
    # handles DesignForge model requests in the same running VESER session.
    if os.environ.get("VESPER_SHARED_BRIDGE", "1") != "0":
        try:
            reply = dispatch_to_shared_vesper(command)
            log.info(f"[VESER] '{command[:60]}' -> '{reply[:80]}'")
            return reply
        except Exception as exc:
            log.warning("Shared VESER bridge unavailable (%s); using local fallback", exc)
    v = get_vesper()
    if v is None:
        return mock_dispatch(command)
    try:
        intent = v.resolve_intent(command)
        reply  = v.dispatch(intent)
        log.info(f"[CMD] '{command[:60]}' → '{str(reply)[:80]}'")
        return reply
    except Exception as e:
        log.error(f"Dispatch error: {e}")
        return f"Error: {e}"

def mock_dispatch(command: str) -> str:
    cmd = command.lower()
    if "open"   in cmd: return f"[MOCK] Opening {command.replace('open','').strip()}, Sir."
    if "close"  in cmd: return f"[MOCK] Closing {command.replace('close','').strip()}, Sir."
    if "play"   in cmd: return f"[MOCK] Playing '{command.replace('play','').strip()}' on YouTube."
    if "volume" in cmd: return "[MOCK] Volume adjusted."
    if "status" in cmd: return "[MOCK] CPU 12%, RAM 4.2/16 GB, Battery 87% charging."
    return f"[MOCK] Received: '{command}'. vesper.py not loaded."

# ── Screen capture ────────────────────────────────────────────────────────────

def capture_screen_bytes(quality: int = 50) -> bytes:
    """Capture screen and return JPEG bytes."""
    try:
        import mss, mss.tools
        from PIL import Image
        with mss.mss() as sct:
            monitor = sct.monitors[1]
            img = sct.grab(monitor)
            # Convert to PIL and resize for streaming
            pil_img = Image.frombytes("RGB", img.size, img.bgra, "raw", "BGRX")
            # Resize to 720p max for performance
            w, h = pil_img.size
            if w > 1280:
                ratio = 1280 / w
                pil_img = pil_img.resize((1280, int(h * ratio)), Image.LANCZOS)
            buf = io.BytesIO()
            pil_img.save(buf, format="JPEG", quality=quality)
            return buf.getvalue()
    except Exception as e:
        # Fallback to pyautogui
        try:
            import pyautogui
            from PIL import Image
            screenshot = pyautogui.screenshot()
            w, h = screenshot.size
            if w > 1280:
                ratio = 1280 / w
                screenshot = screenshot.resize((1280, int(h * ratio)), Image.LANCZOS)
            buf = io.BytesIO()
            screenshot.save(buf, format="JPEG", quality=quality)
            return buf.getvalue()
        except Exception as e2:
            log.error(f"Screen capture failed: {e2}")
            return b""

# ── Routes ────────────────────────────────────────────────────────────────────

@app.route("/ping", methods=["GET"])
def ping():
    return jsonify({"status": "ok", "version": "v5.2", "owner": "Abhinav Singh Chauhan"})


@app.route("/pair", methods=["POST"])
def pair_device():
    data = request.get_json(silent=True) or {}
    try:
        from flagship_services import ContinuityService
        service = ContinuityService(Path(__file__).resolve().parent / "data" / "flagship")
        device = service.pair(str(data.get("code", "")).strip(), str(data.get("name", "Android phone")).strip())
        return jsonify({"status": "paired", "device_id": device["id"], "token": device["token"]})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400

@app.route("/activate", methods=["POST"])
def activate():
    data = request.get_json(silent=True) or {}
    log.info(f"[ACTIVATE] from {data.get('source','?')}")
    try:
        reply = dispatch_to_shared_vesper("hey vesper")
    except Exception:
        return jsonify({"error": "Shared VESPER session is unavailable"}), 503
    return jsonify({"status": "activated", "reply": reply})

@app.route("/command", methods=["POST"])
def command():
    data = request.get_json(silent=True)
    if not data or "command" not in data:
        return jsonify({"error": "Missing command"}), 400
    cmd   = data["command"].strip()
    try:
        reply = dispatch_to_shared_vesper(cmd)
    except MobileSocialError as exc:
        return jsonify({"error": str(exc)}), 409
    except Exception:
        return jsonify({"error": "Shared VESPER session is unavailable"}), 503
    socketio.emit("jarvis_reply", reply)
    return jsonify({"reply": reply, "command": cmd})


@app.route("/mobile/social", methods=["POST"])
def mobile_social():
    data = request.get_json(silent=True) or {}
    platform = str(data.get("platform") or "").strip().lower()
    action = str(data.get("action") or "").strip().lower()
    contact = str(data.get("contact") or "").strip()
    message = str(data.get("message") or "").strip()
    from vesper_os.communications.mobile_social_controls import ACTIONS
    if action in ACTIONS:
        needs_contact = action in {"history", "begin", "nickname", "message"}
        needs_message = action in {"nickname", "message"}
        if (platform not in {"instagram", "whatsapp"} or len(contact) > 100
                or (needs_contact and not contact) or len(message) > 500
                or (needs_message and not message)):
            return jsonify({"error": "Invalid messaging request"}), 400
        try:
            result = dispatch_mobile_social(platform, action, contact, message,
                **{key: data[key] for key in ("duration_minutes", "limit", "older") if key in data})
        except Exception:
            return jsonify({"error": "VESER background messaging is unavailable"}), 503
        if not result.get("ok"):
            return jsonify({"error": result.get("error") or "Messaging action failed"}), 409
        return jsonify({"reply": result.get("text") or "No result returned"})
    if (platform not in {"instagram", "whatsapp"}
            or action not in {"send", "start", "stop", "status", "sync"}
            or (action not in {"status", "sync"} and not 1 <= len(contact) <= 100)
            or (action == "send" and not 1 <= len(message) <= 500)):
        return jsonify({"error": "Invalid platform, action, contact or message"}), 400
    try:
        result = dispatch_mobile_social(platform, action, contact, message)
    except Exception:
        return jsonify({"error": "Shared VESPER messaging session is unavailable"}), 503
    if not result.get("ok"):
        return jsonify({"error": result.get("error") or "Messaging action failed"}), 409
    return jsonify({"reply": result.get("text") or "No result returned"})


@app.route("/mobile/swiggy", methods=["POST"])
def mobile_swiggy():
    """Use the PC's shopping session; the paired phone never receives OAuth tokens."""
    from contextlib import closing
    import websocket

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or payload.get("action") not in {
        "status", "open", "close", "catalog", "call", "confirm"
    }:
        return jsonify({"error": "Invalid Swiggy request"}), 400
    request_id = uuid.uuid4().hex
    bridge_url = os.environ.get("VESPER_BRIDGE_URL", "ws://127.0.0.1:8765")
    try:
        with closing(websocket.create_connection(
            bridge_url, timeout=60, http_proxy_host=None, suppress_origin=True
        )) as bridge:
            bridge.send(json.dumps({**payload, "type": "swiggy", "id": request_id}))
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                result = json.loads(bridge.recv())
                if result.get("id") == request_id:
                    return jsonify(result), 200 if result.get("ok") else 409
    except Exception:
        pass
    return jsonify({"error": "The PC Swiggy session could not be reached."}), 503

@app.route("/chat", methods=["POST"])
def chat():
    """Use the same persistent VESPER session as desktop and mobile commands."""
    data = request.get_json(silent=True)
    if not data or "message" not in data:
        return jsonify({"error": "Missing message"}), 400
    
    message = data["message"].strip()
    try:
        reply = dispatch_to_shared_vesper(message)
    except Exception:
        return jsonify({"error": "Shared VESPER session is unavailable"}), 503
    
    socketio.emit("jarvis_reply", reply)
    return jsonify({"reply": reply, "message": message})


@app.route("/mobile/model/latest", methods=["GET"])
def mobile_latest_model():
    """Small authenticated handoff record for an active Android client."""
    record = Path(__file__).resolve().parent / "runtime" / "mobile_model.json"
    try:
        payload = json.loads(record.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("invalid handoff")
        return jsonify({"job_id": payload["job_id"], "event_id": payload["event_id"],
                        "name": payload.get("name", "VESPER model"),
                        "published_at_ms": payload.get("published_at_ms", 0)})
    except (OSError, ValueError, KeyError, TypeError):
        return jsonify({"job_id": None, "event_id": None})


@app.route("/mobile/model/pose", methods=["POST"])
def mobile_model_pose():
    from contextlib import closing
    import websocket
    pose = request.get_json(silent=True)
    if not isinstance(pose, dict) or len(request.get_data(cache=True)) > 1024:
        return jsonify({"error": "Invalid model pose"}), 400
    try:
        with closing(websocket.create_connection("ws://127.0.0.1:8765", timeout=1)) as ws:
            request_id = uuid.uuid4().hex
            ws.send(json.dumps({"type": "mobile_model_pose", "id": request_id, "job_id": pose.get("job_id"),
                                "orbit": pose.get("orbit")}))
            for _ in range(16):
                reply = json.loads(ws.recv())
                if reply.get("id") == request_id:
                    if reply.get("ok"):
                        return "", 204
                    return jsonify({"error": "Invalid model pose"}), 400
        return jsonify({"error": "Desktop viewer did not accept the pose"}), 503
    except Exception:
        return jsonify({"error": "Desktop viewer connection unavailable"}), 503


class _WebSocketComplete(Response):
    def __call__(self, environ, start_response):
        # The upgraded socket has already written the response and closed.
        raise ConnectionAbortedError()


@app.route("/mobile/model-view/<job_id>", websocket=True)
def mobile_model_view(job_id: str):
    """Relay view updates through the same authenticated address as model downloads."""
    import re
    from simple_websocket import ConnectionClosed, Server
    import websocket

    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        return jsonify({"error": "Invalid model ID"}), 400
    try:
        desktop = websocket.create_connection(
            f"ws://127.0.0.1:8765/mobile/model-view/{job_id}",
            header={"X-Jarvis-Token": request.headers.get("X-Jarvis-Token", "")},
            timeout=3,
        )
    except (OSError, websocket.WebSocketException):
        return jsonify({"error": "Desktop viewer unavailable"}), 503
    try:
        desktop.settimeout(None)
        phone = Server.accept(request.environ, max_message_size=1024)
        closed = threading.Event()

        def send_to_phone():
            try:
                while not closed.is_set():
                    message = desktop.recv()
                    if not message:
                        break
                    phone.send(message)
            except (ConnectionClosed, OSError, websocket.WebSocketException):
                pass
            finally:
                closed.set()

        threading.Thread(target=send_to_phone, name="model-view-relay", daemon=True).start()
        try:
            while not closed.is_set():
                message = phone.receive(timeout=1)
                if isinstance(message, str):
                    desktop.send(message)
        except (ConnectionClosed, OSError, websocket.WebSocketException):
            pass
        finally:
            closed.set()
            try:
                phone.close()
            except (ConnectionClosed, OSError):
                pass
    finally:
        desktop.shutdown()
    return _WebSocketComplete()


@app.route("/mobile/model/<job_id>/model.glb", methods=["GET"])
def mobile_model_file(job_id: str):
    """Serve only a completed job's validated GLB, never an arbitrary path."""
    try:
        from vesper_os.designforge.storage import JobStorage
        storage = JobStorage(os.getenv("DESIGNFORGE_DATA_DIR") or (Path(__file__).resolve().parent / "data" / "designforge"))
        job = storage.load(job_id)
        if str(job.state.value) != "completed" or "model.glb" not in job.files:
            return jsonify({"error": "Model is not complete"}), 409
        model = storage.file(job_id, "model.glb")
        if not model.is_file():
            return jsonify({"error": "Model file is missing"}), 404
        return send_file(model, mimetype="model/gltf-binary", conditional=True)
    except (ValueError, OSError, KeyError):
        return jsonify({"error": "Unknown model"}), 404


@app.route("/screen/snapshot", methods=["GET"])
def screen_snapshot():
    """Single screenshot as JPEG — for screen mirror."""
    quality = int(request.args.get("q", 50))
    img_bytes = capture_screen_bytes(quality)
    if not img_bytes:
        return jsonify({"error": "Screen capture unavailable"}), 500
    b64 = base64.b64encode(img_bytes).decode()
    return jsonify({"image": b64, "format": "jpeg"})

@app.route("/screen/stream")
def screen_stream():
    """MJPEG stream — continuous screen mirror."""
    def generate():
        import time
        while True:
            try:
                frame = capture_screen_bytes(quality=35)
                if frame:
                    yield (b"--frame\r\n"
                           b"Content-Type: image/jpeg\r\n\r\n" + frame + b"\r\n")
                time.sleep(0.1)  # ~10 FPS
            except GeneratorExit:
                break
            except Exception as e:
                log.error(f"Stream error: {e}")
                break
    return Response(generate(), mimetype="multipart/x-mixed-replace; boundary=frame")

@app.route("/control/mouse", methods=["POST"])
def control_mouse():
    """Move mouse to x,y coordinates."""
    data = request.get_json(silent=True) or {}
    x = data.get("x", 0)
    y = data.get("y", 0)
    action = data.get("action", "move")  # move, click, right_click, double_click, scroll
    scroll_dir = data.get("scroll", "down")
    
    try:
        import pyautogui
        pyautogui.FAILSAFE = False
        
        if action == "move":
            pyautogui.moveTo(x, y, duration=0.1)
            return jsonify({"status": "ok", "action": f"moved to ({x},{y})"})
        elif action == "click":
            pyautogui.click(x, y)
            return jsonify({"status": "ok", "action": f"clicked ({x},{y})"})
        elif action == "right_click":
            pyautogui.rightClick(x, y)
            return jsonify({"status": "ok", "action": "right clicked"})
        elif action == "double_click":
            pyautogui.doubleClick(x, y)
            return jsonify({"status": "ok", "action": "double clicked"})
        elif action == "scroll":
            amount = data.get("amount", 3)
            pyautogui.scroll(amount if scroll_dir == "up" else -amount)
            return jsonify({"status": "ok", "action": f"scrolled {scroll_dir}"})
        else:
            return jsonify({"error": "Unknown action"}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/control/keyboard", methods=["POST"])
def control_keyboard():
    """Type text or press keys on laptop."""
    data = request.get_json(silent=True) or {}
    action = data.get("action", "type")  # type, hotkey, press
    text   = data.get("text", "")
    keys   = data.get("keys", [])
    
    try:
        import pyautogui
        if action == "type" and text:
            pyautogui.typewrite(text, interval=0.05)
            return jsonify({"status": "ok", "typed": text})
        elif action == "hotkey" and keys:
            pyautogui.hotkey(*keys)
            return jsonify({"status": "ok", "hotkey": keys})
        elif action == "press" and text:
            pyautogui.press(text)
            return jsonify({"status": "ok", "pressed": text})
        else:
            return jsonify({"error": "Invalid action"}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/screen/info", methods=["GET"])
def screen_info():
    """Get screen resolution for scaling touch coordinates."""
    try:
        import pyautogui
        w, h = pyautogui.size()
        return jsonify({"width": w, "height": h})
    except Exception:
        return jsonify({"width": 1920, "height": 1080})

@app.route("/status", methods=["GET"])
def status():
    reply = dispatch_command("system status")
    return jsonify({"status": reply})

@app.route("/apps/list", methods=["GET"])
def list_apps():
    try:
        from vesper import WINDOWS_APPS
        return jsonify({"apps": list(WINDOWS_APPS.keys())})
    except ImportError:
        return jsonify({"apps": ["chrome","firefox","vs code","spotify","whatsapp",
            "notepad","calculator","file explorer","discord","teams","zoom","vlc",
            "telegram","gmail","youtube","github","claude","gemini","chatgpt"]})

# ── WebSocket ─────────────────────────────────────────────────────────────────

@socketio.on("connect")
def on_connect():
    log.info(f"[WS] Client connected: {request.sid}")
    emit("jarvis_reply", "JARVIS Remote v5.2 connected, Sir.")

@socketio.on("disconnect")
def on_disconnect():
    log.info(f"[WS] Client disconnected: {request.sid}")

@socketio.on("command")
def on_ws_command(data):
    cmd = data.get("command", "") if isinstance(data, dict) else str(data)
    if cmd:
        reply = dispatch_command(cmd)
        emit("jarvis_reply", reply)

@socketio.on("chat")
def on_ws_chat(data):
    msg = data.get("message", "") if isinstance(data, dict) else str(data)
    if msg:
        reply = dispatch_command(msg)
        emit("chat_reply", {"reply": reply, "message": msg})

def _local_ipv4_addresses() -> list[str]:
    """Return usable non-loopback, non-link-local IPv4 addresses for LAN/Tailscale."""
    import ipaddress
    import socket

    ips: list[str] = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("8.8.8.8", 80))
            primary = probe.getsockname()[0]
            if primary:
                ips.append(primary)
        finally:
            probe.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    usable: list[str] = []
    for ip in ips:
        try:
            addr = ipaddress.IPv4Address(ip)
        except ValueError:
            continue
        if addr.is_loopback or addr.is_link_local:
            continue
        usable.append(ip)
    return usable


def _lan_discovery_payload(ips: list[str]) -> bytes:
    return json.dumps({
        "service": "vesper_jarvis",
        "port": 5000,
        "stream_port": int(os.environ.get("JARVIS_STREAM_PORT", "8766")),
        "atlas_port": 8771,
        "ips": ips,
    }).encode("utf-8")


def _run_lan_discovery_beacon() -> None:
    """Advertise VESPER on the local Wi-Fi subnet and answer discovery probes."""
    import socket

    port = int(os.environ.get("VESPER_DISCOVERY_PORT", "5055"))
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.settimeout(2.0)
    bound = False
    try:
        sock.bind(("0.0.0.0", port))
        bound = True
    except OSError as exc:
        log.warning("LAN discovery bind on UDP %d skipped (%s); using outbound beacon", port, exc)
    log.info("VESPER LAN discovery active on UDP %d", port)
    last_beacon = 0.0
    while True:
        now = time.monotonic()
        if now - last_beacon >= 2.0:
            last_beacon = now
            ips = _local_ipv4_addresses()
            if ips:
                payload = _lan_discovery_payload(ips)
                targets = {"255.255.255.255"}
                for ip in ips:
                    if not ip.startswith("100."):
                        parts = ip.split(".")
                        if len(parts) == 4:
                            targets.add(f"{parts[0]}.{parts[1]}.{parts[2]}.255")
                for target in targets:
                    try:
                        sock.sendto(payload, (target, port))
                    except OSError:
                        pass
        if not bound:
            time.sleep(2.0)
            continue
        try:
            data, peer = sock.recvfrom(512)
        except socket.timeout:
            continue
        except OSError:
            time.sleep(1.0)
            continue
        if data.strip().startswith(b"VESPER_DISCOVER"):
            ips = _local_ipv4_addresses()
            if ips:
                try:
                    sock.sendto(_lan_discovery_payload(ips), peer)
                except OSError:
                    pass


# ── Startup ───────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except:
        local_ip = "localhost"

    print("\n" + "="*65)
    print("  🤖  JARVIS Remote Server  v5.2  — Hedremo Corporation")
    print("="*65)
    print(f"\n  📶  WiFi URL    →  http://{local_ip}:5000")
    print(f"  🌐  Remote      →  ngrok http 5000")
    print(f"\n  NEW Endpoints:")
    print(f"     POST /chat              → JARVIS chat")
    print(f"     GET  /screen/snapshot   → screenshot")
    print(f"     GET  /screen/stream     → live MJPEG stream")
    print(f"     POST /control/mouse     → mouse control")
    print(f"     POST /control/keyboard  → keyboard control")
    print(f"     GET  /screen/info       → screen resolution")
    print("="*65 + "\n")

    # In the normal launcher flow the Cursor UI already owns the authoritative
    # VESPER engine and ws://127.0.0.1:8765. Do not warm a second engine here:
    # it can steal the bridge port while the UI backend is still importing.
    if os.environ.get("VESPER_SHARED_BRIDGE", "1") == "0":
        threading.Thread(target=get_vesper, daemon=True).start()
    else:
        log.info("Shared VESPER bridge mode enabled; local engine warmup skipped")
    threading.Thread(target=_run_lan_discovery_beacon, name="vesper-lan-discovery", daemon=True).start()
    socketio.run(app, host="0.0.0.0", port=5000, debug=False,
                 use_reloader=False, allow_unsafe_werkzeug=True,
                 request_handler=SafeRequestHandler)
