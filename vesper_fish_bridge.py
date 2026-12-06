"""Pipe VESER's Gemini Live transcript into the copied Vesper UI Fish engine."""

import asyncio
import json
from pathlib import Path


ENGINE = Path(__file__).resolve().parent / "Vesper UI" / "voice-ipc.mjs"


class FishVoiceBridge:
    def __init__(self, on_audio):
        self.on_audio = on_audio
        self.process = None
        self.reader_task = None
        self.ready = None
        self.done = None
        self.active = False

    async def start(self):
        if not ENGINE.is_file():
            raise RuntimeError("Copied Vesper UI voice engine is missing")
        self.process = await asyncio.create_subprocess_exec(
            "node", str(ENGINE),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(ENGINE.parent),
            limit=8 * 1024 * 1024,
        )
        loop = asyncio.get_running_loop()
        self.ready = loop.create_future()
        self.reader_task = asyncio.create_task(self._read())
        await asyncio.wait_for(self.ready, timeout=10)

    async def _read(self):
        try:
            while line := await self.process.stdout.readline():
                message = json.loads(line)
                kind = message.get("type")
                if kind == "ready" and not self.ready.done():
                    self.ready.set_result(None)
                elif kind == "audio" and self.active:
                    import base64
                    self.on_audio(base64.b64decode(message["data"]))
                elif kind == "done" and self.done and not self.done.done():
                    self.done.set_result(None)
                elif kind == "error":
                    error = RuntimeError("Fish Audio: " + str(message.get("message", "stream failed")))
                    if self.done and not self.done.done():
                        self.done.set_exception(error)
                    elif not self.ready.done():
                        self.ready.set_exception(error)
            if self.done and not self.done.done():
                self.done.set_exception(RuntimeError("Fish voice engine closed early"))
            if self.ready and not self.ready.done():
                error = (await self.process.stderr.read()).decode(errors="replace").strip()
                self.ready.set_exception(RuntimeError(error or "Fish voice engine did not start"))
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if self.done and not self.done.done():
                self.done.set_exception(error)
            if self.ready and not self.ready.done():
                self.ready.set_exception(error)

    async def _send(self, message):
        if not self.process or self.process.returncode is not None:
            raise RuntimeError("Fish voice engine is not running")
        self.process.stdin.write((json.dumps(message) + "\n").encode())
        await self.process.stdin.drain()

    async def begin(self):
        self.active = True
        self.done = asyncio.get_running_loop().create_future()
        await self._send({"type": "begin"})

    async def delta(self, text):
        if self.active and text:
            await self._send({"type": "delta", "text": text})

    async def flush(self):
        if self.active:
            await self._send({"type": "flush"})

    async def finish(self):
        if not self.active:
            return
        await self._send({"type": "finish"})
        try:
            await asyncio.wait_for(self.done, timeout=60)
        finally:
            self.active = False

    async def cancel(self):
        if self.active:
            self.active = False
            if self.done and not self.done.done():
                self.done.set_result(None)
            await self._send({"type": "cancel"})

    async def close(self):
        if not self.process:
            return
        try:
            await self.cancel()
        except Exception:
            pass
        self.process.stdin.close()
        try:
            await asyncio.wait_for(self.process.wait(), timeout=2)
        except TimeoutError:
            self.process.kill()
            await self.process.wait()
        if self.reader_task:
            self.reader_task.cancel()
            await asyncio.gather(self.reader_task, return_exceptions=True)
