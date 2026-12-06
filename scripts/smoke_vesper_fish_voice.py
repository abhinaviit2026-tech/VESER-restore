"""Verify the copied Vesper UI Fish engine without opening a speaker device."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vesper_fish_bridge import FishVoiceBridge


async def main():
    chunks = []
    voice = FishVoiceBridge(chunks.append)
    await voice.start()
    try:
        await voice.begin()
        for piece in ("Systems nominal,", " fully", " operational", " and at",
                      " your command,", " Sir.", " Ready", " to help."):
            await voice.delta(piece)
        await voice.finish()
        samples = sum(map(len, chunks))
        if samples < 2400:
            raise RuntimeError("Fish returned no useful PCM audio")
        print(f"Copied Fish voice returned {samples} PCM bytes in {len(chunks)} chunks")
    finally:
        await voice.close()


asyncio.run(main())
