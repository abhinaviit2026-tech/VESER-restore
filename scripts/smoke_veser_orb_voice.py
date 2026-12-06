"""Start VESER's existing orb voice route, observe readiness, then stop it."""

import asyncio
import json

import websockets


async def main():
    connected = False
    spoken = False
    audio_started = False
    async with websockets.connect("ws://127.0.0.1:8765") as ws:
        await ws.send(json.dumps({"type": "start", "mode": "live", "id": "voice-smoke-start"}))

        async def observe():
            nonlocal connected, spoken, audio_started
            async for raw in ws:
                event = json.loads(raw)
                if event.get("type") == "notification" and "failed" in event.get("title", "").lower():
                    raise RuntimeError(event.get("body", "Voice session failed"))
                if event.get("type") == "state" and event.get("state") == "listening":
                    connected = True
                if event.get("type") == "reply" and event.get("text"):
                    spoken = True
                if event.get("type") == "state" and event.get("state") == "speaking":
                    audio_started = True
                if connected and spoken and audio_started:
                    return

        try:
            await asyncio.wait_for(observe(), timeout=55)
        finally:
            await ws.send(json.dumps({"type": "stop", "id": "voice-smoke-stop"}))
            await asyncio.sleep(1)
    if not connected or not spoken or not audio_started:
        raise RuntimeError("Orb voice did not reach Fish audio playback")
    print("VESER orb connected; Live answer played through Fish audio")


asyncio.run(main())
