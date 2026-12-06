"""
VESPER OS — a voice-first, modular AI operating system.

This package turns VESPER from a single-tool-per-utterance assistant into an
orchestrator that can *select and chain* many tools per spoken command. It is
purely additive: it imports and reuses the engines that already live in the
monolithic ``vesper.py`` (Gemini, Kokoro TTS, ChromaDB memory, the Selenium
WhatsApp/Instagram agents) and never rewrites them.

Public surface
--------------
    from vesper_os import VesperOS
    os_ = VesperOS()
    print(os_.handle("what's the time and search the web for black holes",
                     dry_run=True))
    os_.run()                         # full voice loop

Or from the shell::

    python -m vesper_os --text "find the latest AI news and summarise it" --dry-run
"""

from __future__ import annotations

__version__ = "1.0.0"

# The heavy orchestrator (which imports vesper.py) is loaded lazily so that
# `import vesper_os` stays cheap for tooling, tests and connector authors.
__all__ = ["VesperOS", "run", "__version__"]


def __getattr__(name: str):
    if name == "VesperOS":
        from .app import VesperOS

        return VesperOS
    if name == "run":
        from .app import run

        return run
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
