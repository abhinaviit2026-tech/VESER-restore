"""LLM connector — wraps the bridge's Gemini engine as chainable tools.

These are the glue tools that make multi-step plans read naturally:
``llm.summarize`` digests scraped text before it goes into a Google Doc,
``llm.answer`` is the planner's always-available fallback, and
``llm.extract`` pulls structured fields out of free text for downstream steps.
All are ``side_effects=False`` so they run for real even in dry-run.
"""

from __future__ import annotations

import os
from pathlib import Path

from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec


class LLMConnector(Connector):
    name = "llm"

    def on_load(self) -> None:
        self.gemini = self.bridge.gemini if self.bridge else None

    def health_check(self):
        ok = bool(self.gemini and getattr(self.gemini, "quick_answer", None))
        return ok, "Gemini available" if ok else "no LLM backend configured"

    def tools(self):
        return self.bind_tools([
            ToolSpec(
                name="llm.answer",
                description="Answer a question or hold a conversation using AI. "
                            "The catch-all for anything that isn't a concrete action.",
                params=[ToolParam("text", "string", "the user's question/message", required=True)],
                returns="value=the answer text",
                examples=["what's the capital of France", "explain quantum entanglement",
                          "tell me a joke", "who are you"],
                side_effects=False,
                handler=self._answer,
            ),
            ToolSpec(
                name="llm.summarize",
                description="Summarize or condense a block of text into a short digest.",
                params=[
                    ToolParam("text", "string", "text to summarize", required=True),
                    ToolParam("style", "string", "brief|bullets|headline|detailed"),
                ],
                returns="value=the summary text",
                examples=["summarize this", "give me the gist", "tl;dr", "condense the article"],
                side_effects=False,
                handler=self._summarize,
            ),
            ToolSpec(
                name="llm.transform",
                description="Rewrite/transform text per an instruction "
                            "(translate, change tone, reformat, draft a message).",
                params=[
                    ToolParam("text", "string", "input text", required=True),
                    ToolParam("instruction", "string", "how to transform it", required=True),
                ],
                returns="value=the transformed text",
                examples=["make this more formal", "translate to Hindi", "turn this into an email"],
                side_effects=False,
                handler=self._transform,
            ),
        ])

    # ── handlers ──────────────────────────────────────────────────────────────
    def _answer(self, text: str) -> ToolResult:
        out = self._ask(text, long=False)
        if out is None:
            out = self._local_answer(text)
        return ToolResult.success(value=out, summary=out)

    def _summarize(self, text: str, style: str = "brief") -> ToolResult:
        style_hint = {
            "brief": "in 2-3 crisp sentences",
            "bullets": "as 3-5 short bullet points",
            "headline": "as a single headline sentence",
            "detailed": "as a thorough multi-paragraph summary",
        }.get(style, "in 2-3 crisp sentences")
        prompt = f"Summarize the following {style_hint}:\n\n{text}"
        out = self._ask(prompt, long=(style == "detailed"))
        if out is None:
            # Degrade gracefully: a naive truncation is better than nothing.
            out = (text or "").strip()[:400]
        return ToolResult.success(value=out, summary=out[:200])

    def _transform(self, text: str, instruction: str) -> ToolResult:
        prompt = f"{instruction}\n\nText:\n{text}\n\nReturn only the result."
        out = self._ask(prompt, long=False)
        if out is None:
            return ToolResult.fail("LLM backend is not configured.")
        return ToolResult.success(value=out, summary=out[:200])

    def _ask(self, prompt: str, long: bool) -> str | None:
        if not self.gemini:
            return None
        try:
            return self.gemini.quick_answer(text=prompt, long=long)
        except Exception as e:  # noqa: BLE001
            return None if "key" not in str(e).lower() else None

    def _local_answer(self, text: str) -> str:
        """Small deterministic fallback so llm.answer always has a value."""
        query = (text or "").strip()
        lowered = query.lower()

        if not query or any(greeting == lowered for greeting in ("hi", "hello", "hey")):
            return "Hello. VESPER OS is running, but no LLM backend is configured."

        if "list" in lowered and "file" in lowered and "desktop" in lowered:
            desktop = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
            if not desktop.exists():
                return f"I could not find the desktop folder at {desktop}."
            try:
                entries = sorted(desktop.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            except Exception as e:  # noqa: BLE001
                return f"I could not list the desktop: {e}"
            if not entries:
                return "Your desktop is empty."
            names = [f"{p.name}/" if p.is_dir() else p.name for p in entries[:50]]
            more = len(entries) - len(names)
            suffix = f"\n...and {more} more." if more > 0 else ""
            return "Desktop files:\n" + "\n".join(names) + suffix

        if "search" in lowered or "latest" in lowered or "news" in lowered:
            return (
                "I cannot perform a live web search because no LLM or web-backed "
                "planner is configured. Set GEMINI_API_KEY, or route this through "
                "web.search, and I can fetch current results."
            )

        return (
            f"I received: {query}\n\n"
            "No LLM backend is configured, so I can only provide deterministic "
            "local fallback answers right now."
        )
