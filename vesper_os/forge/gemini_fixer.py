"""Gemini-backed code generation used by Forge repair and practice workflows."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable

log = logging.getLogger("vesper_os.forge.gemini_fixer")

DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")

_SYSTEM_PROMPT = (
    "You are a careful senior Python/JS engineer helping fix a failing command. "
    "Given the command, its error output, and any relevant past lessons, propose the "
    "SMALLEST possible fix. Reply with a short explanation followed by a fenced code "
    "block containing ONLY the corrected file content or patch — no extra commentary "
    "inside the code block."
)


class GeminiFixer:
    """Small Gemini client with an injectable generator for hermetic tests."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        timeout: int = 60,
        generate_fn: Callable[[str], str] | None = None,
    ):
        self.model = model
        self.timeout = timeout
        self._generate_fn = generate_fn
        self._client = None

    def _api_key(self) -> str:
        return (os.environ.get("GEMINI_API_KEY") or os.environ.get("VESPER_GEMINI_API_KEY") or "").strip()

    def is_available(self) -> bool:
        if self._generate_fn is not None:
            return True
        if not self._api_key():
            return False
        try:
            import google.generativeai  # type: ignore  # noqa: F401
            return True
        except Exception:
            return False

    def _model_client(self):
        if self._client is None:
            import google.generativeai as genai  # type: ignore

            genai.configure(api_key=self._api_key())
            self._client = genai.GenerativeModel(
                self.model,
                system_instruction=_SYSTEM_PROMPT,
            )
        return self._client

    def suggest_fix(
        self,
        task_description: str,
        error_text: str,
        past_lessons: list[str] | None = None,
    ) -> str | None:
        """Return the raw Gemini reply (explanation + fenced code), or None."""
        lessons_block = ""
        if past_lessons:
            lessons_block = "\n\nRelevant past lessons:\n" + "\n".join(
                f"- {lesson}" for lesson in past_lessons[:5]
            )
        prompt = (
            f"Task: {task_description}\n\nError encountered:\n{error_text[:4000]}"
            f"{lessons_block}\n\nPropose a fix."
        )
        try:
            if self._generate_fn is not None:
                return (self._generate_fn(f"{_SYSTEM_PROMPT}\n\n{prompt}") or "").strip() or None
            if not self.is_available():
                return None
            response = self._model_client().generate_content(
                prompt,
                generation_config={"temperature": 0.2, "max_output_tokens": 8192},
                request_options={"timeout": self.timeout},
            )
            return (getattr(response, "text", "") or "").strip() or None
        except Exception as exc:  # noqa: BLE001
            log.warning("Gemini fix suggestion failed: %s", exc)
            return None


def extract_code_block(reply: str) -> str | None:
    """Pull the first fenced code block out of a model reply, if any."""
    if not reply:
        return None
    lines = reply.splitlines()
    start = end = -1
    for index, line in enumerate(lines):
        if line.strip().startswith("```"):
            if start == -1:
                start = index
            else:
                end = index
                break
    if start == -1 or end == -1:
        return None
    return "\n".join(lines[start + 1:end])
