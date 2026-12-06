"""Verify loud speech can interrupt Fish playback in the VESER mic loop."""

import asyncio
import struct
import sys
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vesper_live


class Mic:
    def read(self, _size, exception_on_overflow=False):
        return struct.pack("<h", 4000) * vesper_live.CHUNK_SIZE

    def stop_stream(self):
        pass

    def close(self):
        pass


async def main():
    stop = asyncio.Event()
    barge = asyncio.Event()
    calls = []

    class Session:
        async def send_realtime_input(self, **kwargs):
            calls.append(kwargs)
            if "activity_start" in kwargs:
                stop.set()

    vesper_live.gemini_is_speaking = True
    vesper_live.last_audio_recv_time = time.time()
    vesper_live.mic_cooldown_until = 0
    device = {"index": 0, "name": "test microphone", "rate": 16000}
    with (patch.object(vesper_live, "select_input_device", return_value=device),
          patch.object(vesper_live, "_supported_capture_rate", return_value=16000),
          patch.object(vesper_live.pa, "open", return_value=Mic())):
        await asyncio.wait_for(vesper_live.listen_and_send(
            Session(), stop_event=stop, barge_event=barge), timeout=5)
    assert barge.is_set()
    assert any("activity_start" in call for call in calls)
    print("Loud speech interrupted Fish playback and reached Gemini Live")


asyncio.run(main())
