"""ToolRegistry — the unified catalog of every tool in the system.

Both in-process connectors and external MCP servers register their tools here,
so the planner sees one flat namespace. Two consumers read from it:

* the planner, which needs a *shortlist* of relevant tools (semantic search) and
  a compact text catalog;
* native Gemini function-calling (optional), via :meth:`gemini_declarations`.

Semantic routing matters because Gemini's native function-calling degrades once
you pass it more than a few dozen declarations, and the full system has 100+
tools. We embed each tool's description+paraphrases once and cosine-rank them
against the utterance, passing only the top-k to the planner.

Embeddings are optional: if no ``embed_fn`` is supplied (or it fails), the
registry transparently falls back to a token-overlap scorer so routing still
works offline and in tests.
"""

from __future__ import annotations

import logging
import math
import re
from typing import Callable

from .connector import ToolSpec
from .errors import DuplicateToolError, ToolNotFoundError

log = logging.getLogger("vesper_os.registry")

_WORD_RE = re.compile(r"[\w]+", re.UNICODE)


def _tokens(text: str) -> list[str]:
    return _WORD_RE.findall(text.lower())


class ToolRegistry:
    def __init__(self, embed_fn: Callable[[list[str]], list[list[float]]] | None = None):
        self._tools: dict[str, ToolSpec] = {}
        self._by_connector: dict[str, list[str]] = {}
        self._embed_fn = embed_fn
        # Semantic index state.
        self._index_names: list[str] = []
        self._index_vecs: list[list[float]] = []
        self._index_tokens: list[set[str]] = []
        self._dirty = True

    # ── registration ──────────────────────────────────────────────────────────
    def register(self, connector: str, spec: ToolSpec) -> None:
        spec.connector = connector or spec.connector
        if spec.name in self._tools:
            existing = self._tools[spec.name].connector
            raise DuplicateToolError(
                f"Tool {spec.name!r} from {connector!r} clashes with one already "
                f"registered by {existing!r}."
            )
        self._tools[spec.name] = spec
        self._by_connector.setdefault(spec.connector, []).append(spec.name)
        self._dirty = True

    def register_many(self, connector: str, specs: list[ToolSpec]) -> None:
        for s in specs:
            self.register(connector, s)

    def unregister_connector(self, connector: str) -> None:
        for name in self._by_connector.pop(connector, []):
            self._tools.pop(name, None)
        self._dirty = True

    # ── lookup ────────────────────────────────────────────────────────────────
    def get(self, name: str) -> ToolSpec:
        try:
            return self._tools[name]
        except KeyError:
            raise ToolNotFoundError(f"No tool named {name!r}.") from None

    def exists(self, name: str) -> bool:
        return name in self._tools

    def all(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def names(self) -> list[str]:
        return list(self._tools)

    def connector_of(self, tool_name: str) -> str:
        return self.get(tool_name).connector

    def __len__(self) -> int:
        return len(self._tools)

    # ── interop ───────────────────────────────────────────────────────────────
    def gemini_declarations(self) -> list[dict]:
        return [{"function_declarations": [s.to_gemini_declaration() for s in self._tools.values()]}]

    def catalog_text(self, names: list[str] | None = None) -> str:
        specs = (
            [self._tools[n] for n in names if n in self._tools]
            if names is not None
            else list(self._tools.values())
        )
        return "\n".join(s.catalog_line() for s in specs)

    # ── semantic routing ──────────────────────────────────────────────────────
    def build_semantic_index(self) -> None:
        """(Re)build the embedding/token index over all registered tools."""
        self._index_names = list(self._tools)
        texts = [self._tools[n].index_text() for n in self._index_names]
        self._index_tokens = [set(_tokens(t)) for t in texts]
        self._index_vecs = []
        if self._embed_fn and texts:
            try:
                vecs = self._embed_fn(texts)
                if vecs and len(vecs) == len(texts):
                    self._index_vecs = [_normalize(v) for v in vecs]
            except Exception as e:  # noqa: BLE001
                log.warning("embedding index failed, using lexical fallback: %s", e)
                self._index_vecs = []
        self._dirty = False

    def semantic_search(self, query: str, k: int = 14) -> list[ToolSpec]:
        """Return up to ``k`` tools most relevant to ``query``.

        Uses cosine similarity over embeddings when available, otherwise a
        token-overlap (Jaccard-ish) score. Always returns *something* sensible.
        """
        if self._dirty:
            self.build_semantic_index()
        if not self._index_names:
            return []
        if k <= 0 or k >= len(self._index_names):
            scored_all = True
        else:
            scored_all = False

        scores: list[tuple[float, str]] = []
        if self._index_vecs and self._embed_fn:
            try:
                qv = _normalize(self._embed_fn([query])[0])
                for name, vec in zip(self._index_names, self._index_vecs):
                    scores.append((_dot(qv, vec), name))
            except Exception as e:  # noqa: BLE001
                log.debug("query embedding failed, lexical fallback: %s", e)
                scores = []
        if not scores:
            q = set(_tokens(query))
            for name, toks in zip(self._index_names, self._index_tokens):
                inter = len(q & toks)
                denom = math.sqrt(len(q) * len(toks)) or 1.0
                # Bonus when the connector or tool name itself appears.
                bonus = 0.5 if any(part in q for part in name.split(".")) else 0.0
                scores.append((inter / denom + bonus, name))

        scores.sort(key=lambda x: x[0], reverse=True)
        chosen = scores if scored_all else scores[:k]
        return [self._tools[n] for _, n in chosen]


def _normalize(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))
