import os
import struct
import asyncio
import logging
import threading
import queue
import websockets
from typing import Optional, Callable, Dict, Any, List
from urllib.parse import urlparse
try:
    import sounddevice as sd
except ImportError:
    sd = None
try:
    import numpy as np
    from scipy import signal
except ImportError:
    np = None
    signal = None

logger = logging.getLogger(__name__)

def enumerate_devices() -> List[Dict[str, Any]]:
    """List all audio devices with details."""
    if sd is None:
        logger.warning("sounddevice not installed.")
        return []
    
    devices_info = []
    try:
        devices = sd.query_devices()
        for idx, dev in enumerate(devices):
            devices_info.append({
                'index': idx,
                'name': dev['name'],
                'max_input_channels': dev['max_input_channels'],
                'max_output_channels': dev['max_output_channels'],
                'default_samplerate': dev['default_samplerate'],
                'hostapi': dev['hostapi']
            })
    except Exception as e:
        logger.error(f"Error enumerating devices: {e}")
    return devices_info

def select_device(name_or_index: str, kind: str) -> Optional[Dict[str, Any]]:
    """Find a device by name or index."""
    devices = enumerate_devices()
    if not devices:
        return None
    
    try:
        idx = int(name_or_index)
        if 0 <= idx < len(devices):
            return devices[idx]
    except ValueError:
        pass

    for dev in devices:
        if name_or_index.lower() in dev['name'].lower():
            if kind == 'input' and dev['max_input_channels'] > 0:
                return dev
            elif kind == 'output' and dev['max_output_channels'] > 0:
                return dev
    return None

class CallAudioResampler:
    """Handles basic audio resampling."""
    @staticmethod
    def resample(audio_data: bytes, orig_sr: int, target_sr: int, channels: int = 1) -> bytes:
        if orig_sr == target_sr:
            return audio_data
            
        if np is None or signal is None:
            logger.warning("numpy/scipy not available, returning original audio")
            return audio_data
            
        arr = np.frombuffer(audio_data, dtype=np.int16)
        resampled = signal.resample_poly(arr, target_sr, orig_sr)
        return resampled.astype(np.int16).tobytes()

class CallAudioDeviceBridge:
    """PC-side audio bridge using sounddevice."""
    
    def __init__(self):
        self.input_device_name = os.environ.get("CALL_AUDIO_INPUT_DEVICE")
        self.output_device_name = os.environ.get("CALL_AUDIO_OUTPUT_DEVICE")
        self.input_stream: Optional[sd.InputStream] = None
        self.output_stream: Optional[sd.OutputStream] = None
        self.on_audio_rx: Optional[Callable[[bytes], None]] = None
        self._running = False
        
    def start(self):
        if sd is None:
            logger.error("sounddevice is required for CallAudioDeviceBridge")
            return
            
        self._running = True
        
        in_dev = select_device(self.input_device_name, 'input') if self.input_device_name else None
        out_dev = select_device(self.output_device_name, 'output') if self.output_device_name else None
        
        if in_dev:
            logger.info(f"Starting input stream on {in_dev['name']}")
            self.input_stream = sd.InputStream(
                device=in_dev['index'],
                channels=1,
                samplerate=16000,
                dtype='int16',
                callback=self._in_callback,
                blocksize=1024
            )
            self.input_stream.start()
            
        if out_dev:
            logger.info(f"Starting output stream on {out_dev['name']}")
            self.output_stream = sd.OutputStream(
                device=out_dev['index'],
                channels=1,
                samplerate=24000,
                dtype='int16',
                blocksize=1024
            )
            self.output_stream.start()
            
    def _in_callback(self, indata, frames, time, status):
        if status:
            logger.warning(f"Input stream status: {status}")
        if self.on_audio_rx and self._running:
            self.on_audio_rx(indata.tobytes())
            
    def send_audio(self, audio_data: bytes):
        if self.output_stream and self._running:
            try:
                arr = np.frombuffer(audio_data, dtype=np.int16).reshape(-1, 1)
                self.output_stream.write(arr)
            except Exception as e:
                logger.error(f"Error writing to output stream: {e}")
                
    def stop(self):
        self._running = False
        if self.input_stream:
            self.input_stream.stop()
            self.input_stream.close()
            self.input_stream = None
        if self.output_stream:
            self.output_stream.stop()
            self.output_stream.close()
            self.output_stream = None


class WebSocketCallAudioBridge:
    """WebSocket bridge for Android streaming audio."""
    
    MAGIC_HEADER = b'VCA1'
    HEADER_FORMAT = ">4s Q I H H"
    HEADER_SIZE = struct.calcsize(HEADER_FORMAT)  # 20 bytes
    
    def __init__(self, port: int = 8770, token: str = ""):
        self.port = port
        self.token = token or os.environ.get("JARVIS_TOKEN", "")
        self.on_audio_rx: Optional[Callable[[bytes, int], None]] = None
        self.on_phone_audio: Optional[Callable[[bytes], None]] = None
        self._clients = set()
        self._server = None
        self._running = False
        self._loop = None
        self._seq = 0
        self._resampler = CallAudioResampler()

    def _check_auth(self, websocket, path_or_query: str = "") -> bool:
        if not self.token:
            return True
        # Check query string (?token=...)
        req = getattr(websocket, "request", None)
        raw_path = path_or_query
        if not raw_path and req and hasattr(req, "path"):
            raw_path = req.path
        if not raw_path:
            raw_path = getattr(websocket, "path", "")
            
        if "token=" in (raw_path or ""):
            import urllib.parse
            parsed = urllib.parse.urlparse(raw_path)
            params = urllib.parse.parse_qs(parsed.query)
            if params.get("token", [None])[0] == self.token:
                return True
        # Check headers across all websockets versions
        headers = {}
        if req and hasattr(req, "headers"):
            headers = req.headers
        else:
            headers = getattr(websocket, "request_headers", None) or getattr(websocket, "headers", {})
        if headers.get("X-Jarvis-Token") == self.token:
            return True
        return False

    async def _handle_client(self, websocket, *args, **kwargs):
        req_path = ""
        if args and isinstance(args[0], str):
            req_path = args[0]
        else:
            req = getattr(websocket, "request", None)
            if req and hasattr(req, "path"):
                req_path = req.path
            else:
                req_path = getattr(websocket, "path", "")
                
        if not self._check_auth(websocket, req_path):
            logger.warning(f"Unauthorized call audio websocket connection attempt. req_path='{req_path}'")
            await websocket.close(1008, "Unauthorized")
            return
            
        logger.info(f"Phone audio connected from {getattr(websocket, 'remote_address', 'unknown')}")
        self._clients.add(websocket)
        try:
            async for message in websocket:
                if isinstance(message, bytes):
                    self._parse_message(message)
        except websockets.exceptions.ConnectionClosed:
            pass
        finally:
            logger.info("Phone audio disconnected")
            self._clients.discard(websocket)
            
    def _parse_message(self, message: bytes):
        if len(message) < self.HEADER_SIZE:
            return
            
        magic, seq, sr, channels, bps = struct.unpack(self.HEADER_FORMAT, message[:self.HEADER_SIZE])
        if magic != self.MAGIC_HEADER:
            return
            
        payload = message[self.HEADER_SIZE:]
        if self.on_phone_audio:
            self.on_phone_audio(payload)
        elif self.on_audio_rx:
            self.on_audio_rx(payload, sr)
            
    def send_audio(self, pcm_data: bytes, sr: int = 16000, seq: int = 0):
        if not self._clients or not pcm_data:
            return
        self._seq += 1
        header = struct.pack(self.HEADER_FORMAT, self.MAGIC_HEADER, self._seq, sr, 1, 16)
        msg = header + pcm_data
        
        loop = self._loop or asyncio.get_event_loop()
        for client in list(self._clients):
            asyncio.run_coroutine_threadsafe(self._safe_send(client, msg), loop)

    def send_audio_to_phone(self, pcm_data: bytes):
        """Called by Gemini Live (which produces 24kHz or 16kHz) to forward audio to phone."""
        # Resample to 16kHz for phone in-call AudioTrack if needed
        resampled = pcm_data
        if len(pcm_data) % 3 == 0 and len(pcm_data) > 0:
            # likely 24kHz
            try:
                resampled = self._resampler.resample(pcm_data, 24000, 16000)
            except Exception:
                pass
        self.send_audio(resampled, sr=16000)
            
    async def _safe_send(self, client, msg):
        try:
            await client.send(msg)
        except Exception:
            pass
            
    async def _start_server(self):
        # Compatible with websockets 10+ and 14+
        self._server = await websockets.serve(self._handle_client, "0.0.0.0", self.port)
        logger.info(f"WebSocketCallAudioBridge listening on :{self.port}")

    def start(self):
        """Run the audio bridge server synchronously (intended for a daemon thread)."""
        self._running = True
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        loop.run_until_complete(self._start_server())
        try:
            loop.run_forever()
        finally:
            loop.close()
        
    async def stop_async(self):
        self._running = False
        if self._server:
            self._server.close()
            try:
                await self._server.wait_closed()
            except Exception:
                pass

    def stop(self):
        self._running = False
        if self._server:
            if self._loop and self._loop.is_running():
                self._loop.call_soon_threadsafe(self._server.close)
            else:
                self._server.close()
