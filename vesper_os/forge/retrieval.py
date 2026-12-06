"""Retrieval of relevant past lessons for a new coding task.

Uses a hand-rolled BM25-style lexical scorer as the always-available fallback
(no extra dependency), with an optional cosine-similarity pass when an
embedding function is supplied (e.g. ``vesper_os.app.VesperOS.bridge.embed``).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Callable

from .models import CodingRecord
from .storage import LearningStore

_WORD_RE = re.compile(r"[a-z0-9_./]+")

_BM25_K1 = 1.5
_BM25_B = 0.75


def _tokens(text: str) -> list[str]:
    return _WORD_RE.findall((text or "").lower())


def _record_text(record: CodingRecord) -> str:
    parts = [
        record.user_request,
        " ".join(record.tags),
        record.root_cause_analysis,
        " ".join(record.errors_seen),
        record.lesson_learned,
        record.reusable_pattern,
        record.when_to_reuse,
        " ".join(record.files_changed),
        " ".join(record.files_read),
    ]
    return " ".join(p for p in parts if p)


@dataclass
class ScoredLesson:
    record: CodingRecord
    score: float


class LessonRetriever:
    def __init__(self, store: LearningStore, embed_fn: Callable[[list[str]], list[list[float]]] | None = None):
        self.store = store
        self.embed_fn = embed_fn

    def get_relevant_lessons(
        self,
        query: str,
        tags: list[str] | None = None,
        limit: int = 5,
    ) -> list[CodingRecord]:
        records = self.store.all_records()
        if tags:
            wanted = {t.lower() for t in tags}
            records = [r for r in records if wanted & {t.lower() for t in r.tags}]
        if not records:
            return []

        scored = self._bm25_scores(query, records)
        if self.embed_fn:
            try:
                scored = self._blend_with_embeddings(query, records, scored)
            except Exception:  # noqa: BLE001 - embeddings are a best-effort boost
                pass

        scored.sort(key=lambda s: s.score, reverse=True)
        return [s.record for s in scored[:limit] if s.score > 0] or [s.record for s in scored[:limit]]

    def search_by_error(self, error_message: str, limit: int = 5) -> list[CodingRecord]:
        needle = _tokens(error_message)
        if not needle:
            return []
        needle_set = set(needle)
        hits = []
        for r in self.store.all_records():
            haystack = set()
            for e in r.errors_seen:
                haystack |= set(_tokens(e))
            overlap = len(needle_set & haystack)
            if overlap:
                hits.append(ScoredLesson(r, overlap / max(len(needle_set), 1)))
        hits.sort(key=lambda s: s.score, reverse=True)
        return [s.record for s in hits[:limit]]

    def search_by_path(self, path_fragment: str, limit: int = 5) -> list[CodingRecord]:
        frag = path_fragment.lower().replace("\\", "/")
        hits = []
        for r in self.store.all_records():
            paths = [p.lower().replace("\\", "/") for p in (r.files_changed + r.files_read)]
            if any(frag in p for p in paths):
                hits.append(r)
        return hits[:limit]

    def _bm25_scores(self, query: str, records: list[CodingRecord]) -> list[ScoredLesson]:
        query_tokens = _tokens(query)
        if not query_tokens:
            return [ScoredLesson(r, 0.0) for r in records]

        docs = [_tokens(_record_text(r)) for r in records]
        n_docs = len(docs)
        avg_len = sum(len(d) for d in docs) / n_docs if n_docs else 0.0
        doc_freq = Counter()
        for doc in docs:
            doc_freq.update(set(doc))

        scores = []
        for record, doc in zip(records, docs):
            term_freq = Counter(doc)
            doc_len = len(doc) or 1
            score = 0.0
            for term in set(query_tokens):
                df = doc_freq.get(term, 0)
                if df == 0:
                    continue
                idf = math.log(1 + (n_docs - df + 0.5) / (df + 0.5))
                tf = term_freq.get(term, 0)
                denom = tf + _BM25_K1 * (1 - _BM25_B + _BM25_B * doc_len / (avg_len or 1))
                score += idf * (tf * (_BM25_K1 + 1)) / (denom or 1)
            scores.append(ScoredLesson(record, score))
        return scores

    def _blend_with_embeddings(
        self, query: str, records: list[CodingRecord], base: list[ScoredLesson]
    ) -> list[ScoredLesson]:
        texts = [_record_text(r) for r in records]
        vecs = self.embed_fn([query] + texts)
        if not vecs or len(vecs) != len(texts) + 1:
            return base
        qv = _normalize(vecs[0])
        blended = []
        for scored, vec in zip(base, vecs[1:]):
            cos = _dot(qv, _normalize(vec))
            blended.append(ScoredLesson(scored.record, 0.5 * scored.score + 0.5 * max(cos, 0.0)))
        return blended


def _normalize(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))
