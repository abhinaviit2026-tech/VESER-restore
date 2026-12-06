"""Credential loading and client configuration for Vesper's Gemini Live sessions."""

from pathlib import Path

from google import genai
from google.genai import types


KEY_FILE = Path(__file__).resolve().with_name(".gemini-key")
FEATURE_KEY_FILES = {"voice": ".gemini-key", "vision": ".gemini-key-vision", "tasks": ".gemini-key-tasks"}


class VoiceAuthorizationError(RuntimeError):
    """An API key must be repaired before the Live session can start."""


def read_gemini_key(feature: str = "voice") -> str:
    key_file = KEY_FILE.with_name(FEATURE_KEY_FILES[feature])
    try:
        key = key_file.read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeError):
        raise VoiceAuthorizationError(
            f"Gemini Live could not read {key_file.name} in the VESER folder."
        ) from None
    if not key or any(char.isspace() for char in key):
        raise VoiceAuthorizationError(
            f"Gemini Live needs a single API key in {key_file.name} in the VESER folder."
        )
    return key


def create_live_client(feature: str = "voice") -> genai.Client:
    return genai.Client(
        api_key=read_gemini_key(feature),
        vertexai=False,
        http_options=types.HttpOptions(
            # The SDK appends /ws to this URL.
            base_url="https://generativelanguage.googleapis.com",
            api_version="v1beta",
        ),
    )
