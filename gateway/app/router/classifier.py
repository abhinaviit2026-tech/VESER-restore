"""
Request classifier — the brain of AUTO mode.

A deterministic, dependency-free heuristic that inspects the request and labels
it with a *task type* + required *features* + size signals. It is intentionally
NOT an LLM call: classification must add ~zero latency and cost to every request.
The signals it produces drive `router.py`'s candidate selection.

Detection precedence (most specific wins): vision → tool-use → long-context →
code → math → reasoning → translation → research → creative → chat (default).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.providers.types import Capability, ChatRequest

# Compiled once at import.
_CODE = re.compile(
    r"```|\b(def|class|function|import|public\s+static|console\.log|"
    r"println|#include|SELECT\s+.*\s+FROM|npm |pip install|git |regex|"
    r"stack trace|traceback|compile|refactor|debug|unit test)\b", re.I)
_MATH = re.compile(
    r"\b(integral|derivative|equation|solve for|theorem|probability|matrix|"
    r"factorial|prime|algebra|calculus|geometry|\d+\s*[\+\-\*/\^]\s*\d+)\b", re.I)
_REASON = re.compile(
    r"\b(why|prove|explain step by step|reason|logic|deduce|infer|"
    r"step[- ]by[- ]step|think through|analy[sz]e|trade[- ]off)\b", re.I)
_TRANSLATE = re.compile(
    r"\b(translate|translation|in (french|spanish|german|hindi|japanese|chinese|"
    r"arabic|korean|italian|portuguese)|to (english|french|spanish|hindi))\b", re.I)
_RESEARCH = re.compile(
    r"\b(research|latest|breaking news|news about|current events|cite|sources?|"
    r"according to|who won|stock price|search the web|look (?:it )?up|"
    r"as of (?:today|now)|up[- ]to[- ]date)\b", re.I)
_CREATIVE = re.compile(
    r"\b(write a (poem|story|song|essay|script)|imagine|fiction|haiku|"
    r"creative|brainstorm|tagline|slogan|lyrics)\b", re.I)


@dataclass
class Classification:
    task: str
    features: set[Capability] = field(default_factory=set)
    estimated_tokens: int = 0
    latency_sensitive: bool = False
    reason: str = ""


def _estimate_tokens(req: ChatRequest) -> int:
    chars = sum(len(m.content) for m in req.messages)
    return max(1, chars // 4)


def classify(req: ChatRequest, long_context_threshold: int = 16000) -> Classification:
    text = "\n".join(m.content for m in req.messages if m.role != "system")
    est = _estimate_tokens(req)
    features: set[Capability] = set()

    has_images = any(m.images for m in req.messages)
    if has_images:
        features.add(Capability.vision)
    if req.tools:
        features.add(Capability.tools)

    # 1. Vision dominates — needs a multimodal model.
    if has_images:
        return Classification("vision", features, est, reason="image content present")

    # 2. Explicit tool/function calling.
    if req.tools:
        # Tool use pairs well with strong reasoning models; treat as reasoning
        # but keep the tools capability requirement.
        return Classification("reasoning", features, est, reason="tools requested")

    # 3. Long context — overrides content type (need a big window).
    if est > long_context_threshold:
        return Classification("long_context", features, est,
                              reason=f"~{est} tokens > {long_context_threshold}")

    # 4. Content-type heuristics (specific → general).
    short_casual = est < 60
    if _CODE.search(text):
        return Classification("code", features, est, reason="code markers")
    if _MATH.search(text):
        return Classification("math", features, est, reason="math markers")
    if _TRANSLATE.search(text):
        return Classification("translation", features, est, reason="translation request")
    if _RESEARCH.search(text):
        features.add(Capability.web_search)
        return Classification("research", features, est, reason="research/recency markers")
    if _CREATIVE.search(text):
        return Classification("creative", features, est, reason="creative request")
    if _REASON.search(text) and not short_casual:
        return Classification("reasoning", features, est, reason="reasoning markers")

    # 5. Default: fast casual chat (latency-sensitive).
    return Classification("chat", features, est, latency_sensitive=True,
                          reason="default casual chat")
