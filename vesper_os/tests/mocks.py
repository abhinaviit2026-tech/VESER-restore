"""Test doubles: a mock LLM (returns scripted plan JSON) and mock connectors."""

from __future__ import annotations

import hashlib
import math

from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec


def hash_embed(text: str, dim: int = 128) -> list[float]:
    vec = [0.0] * dim
    for tok in text.lower().split():
        h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
        vec[h % dim] += 1.0
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


class MockLLM:
    """Stand-in for GeminiEngine. Returns whatever JSON it is told to."""

    def __init__(self, response: str = ""):
        self.response = response
        self.calls: list[dict] = []

    def set_response(self, response: str) -> None:
        self.response = response

    def quick_answer(self, text="", context="", tone_prompt="", long=False, max_tokens=None):
        self.calls.append({"text": text, "context": context, "long": long})
        return self.response


def embed_batch(texts: list[str]) -> list[list[float]]:
    return [hash_embed(t) for t in texts]


class MockConnector(Connector):
    """Connector exposing tools that exercise chaining, refs, retries, errors."""

    name = "mock"

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fail_count = 0          # how many times mock.flaky has failed so far

    def tools(self):
        return self.bind_tools([
            ToolSpec(name="mock.echo", description="Echo the input text back.",
                     params=[ToolParam("text", "string", "text", required=True)],
                     returns="value=the same text",
                     examples=["echo something", "repeat this"],
                     side_effects=False, handler=self._echo),
            ToolSpec(name="mock.produce_url", description="Produce a fake URL for chaining tests.",
                     params=[ToolParam("name", "string", "label")],
                     returns="value=url; data.url",
                     examples=["produce a url", "make a link"],
                     side_effects=False, handler=self._produce_url),
            ToolSpec(name="mock.consume", description="Consume a url and a note.",
                     params=[ToolParam("url", "string", "a url", required=True),
                             ToolParam("note", "string", "a note")],
                     returns="value=confirmation",
                     examples=["consume a url"],
                     side_effects=False, handler=self._consume),
            ToolSpec(name="mock.fail", description="Always fails.",
                     params=[], returns="value=never",
                     examples=["always fail"], side_effects=False, handler=self._fail),
            ToolSpec(name="mock.flaky", description="Fails twice then succeeds.",
                     params=[], returns="value=ok after retries",
                     examples=["flaky"], side_effects=False, handler=self._flaky),
            ToolSpec(name="mock.side_effect", description="A side-effecting tool.",
                     params=[ToolParam("x", "string", "x")],
                     returns="value=did it; data.url",
                     examples=["do a side effect"], side_effects=True, handler=self._side),
        ])

    def _echo(self, text):
        return ToolResult.success(value=text, summary=f"echo: {text}")

    def _produce_url(self, name=""):
        url = f"https://example.com/{name or 'item'}"
        return ToolResult.success(value=url, summary="made url", url=url)

    def _consume(self, url, note=""):
        return ToolResult.success(value=f"consumed {url} ({note})", summary="consumed")

    def _fail(self):
        return ToolResult.fail("intentional failure")

    def _flaky(self):
        if self.fail_count < 2:
            self.fail_count += 1
            return ToolResult.fail(f"flaky attempt {self.fail_count}")
        return ToolResult.success(value="ok", summary="recovered")

    def _side(self, x=""):
        return ToolResult.success(value=f"did {x}", summary="side effect ran",
                                  url="https://example.com/real")
