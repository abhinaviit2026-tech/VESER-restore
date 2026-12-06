"""No-window Windows Media Player worker used by Vesper."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pygame


def main() -> int:
    if len(sys.argv) < 2:
        return 2
    audio = Path(sys.argv[1]).resolve()
    if not audio.is_file():
        return 3
    pygame.mixer.init()
    pygame.mixer.music.set_volume(1.0)
    pygame.mixer.music.load(str(audio))
    pygame.mixer.music.play()
    try:
        while pygame.mixer.music.get_busy():
            time.sleep(.25)
    finally:
        pygame.mixer.music.stop()
        pygame.mixer.quit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
