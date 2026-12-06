"""Qdrant-backed vector memory for VESPER OS.

This module provides :class:`QdrantMemory`, a production-grade vector-search
memory store that replaces the earlier in-memory / ChromaDB approach.

Fallback Strategy
=================
If ``qdrant-client`` is not installed **or** the Qdrant server is unreachable,
the class transparently degrades to an in-memory list that performs brute-force
cosine-similarity search.  This keeps dev/test environments working without a
running Qdrant instance.

Thread Safety
=============
All public methods acquire a ``threading.Lock`` before mutating or reading
shared state, making the class safe for concurrent access from the voice loop,
background tasks, and API handlers.

Usage
-----
>>> from vesper_os.core.vector_memory import QdrantMemory
>>> mem = QdrantMemory(embed_fn=my_embed)
>>> mem.store("user", "I prefer dark mode")
>>> results = mem.search("display preferences", k=3)
>>> for r in results:
...     print(r["text"], r["score"])

Dependencies
------------
*   Required: none beyond the standard library.
*   Optional: ``qdrant-client`` (pip install qdrant-client).
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

log = logging.getLogger("vesper_os.vector_memory")

# ---------------------------------------------------------------------------
# Attempt to import the Qdrant client
# ---------------------------------------------------------------------------
_QDRANT_AVAILABLE = False
try:
    from qdrant_client import QdrantClient  # type: ignore[import-untyped]
    from qdrant_client.models import (  # type: ignore[import-untyped]
        Distance,
        PointStruct,
        VectorParams,
        Filter,
        FieldCondition,
        MatchValue,
    )
    _QDRANT_AVAILABLE = True
    log.debug("qdrant-client detected")
except ImportError:
    log.info(
        "qdrant-client is not installed; QdrantMemory will use "
        "in-memory fallback with cosine similarity"
    )

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
_DEFAULT_QDRANT_URL: str = "localhost:6333"
_DEFAULT_COLLECTION: str = "vesper_memory"


# ---------------------------------------------------------------------------
# QdrantMemory
# ---------------------------------------------------------------------------
class QdrantMemory:
    """Production vector memory store backed by Qdrant (with in-memory fallback).

    Parameters
    ----------
    embed_fn : Callable[[str], list[float]]
        A function that converts a text string into an embedding vector.
        This follows the same pattern used by :class:`ToolRegistry`.
    collection : str, optional
        Qdrant collection name (default ``"vesper_memory"``).
    qdrant_url : str | None, optional
        Qdrant server URL.  Defaults to the ``QDRANT_URL`` env var, falling
        back to ``"localhost:6333"``.
    vector_size : int | None, optional
        Dimensionality of the embedding vectors.  If not supplied it is
        inferred from the first ``store()`` call.
    """

    def __init__(
        self,
        embed_fn: Callable[[str], list[float]],
        *,
        collection: str = _DEFAULT_COLLECTION,
        qdrant_url: Optional[str] = None,
        vector_size: Optional[int] = None,
    ) -> None:
        self._embed_fn = embed_fn
        self._collection = collection
        self._vector_size = vector_size
        self._lock = threading.Lock()

        # --- Qdrant client setup ------------------------------------------
        self._client: Any | None = None
        self._using_qdrant: bool = False

        if _QDRANT_AVAILABLE:
            url = qdrant_url or os.environ.get("QDRANT_URL", _DEFAULT_QDRANT_URL)
            try:
                path = os.environ.get("VESPER_QDRANT_PATH")
                self._client = QdrantClient(path=path) if path and not qdrant_url else QdrantClient(url=url, timeout=5)
                # Quick connectivity test
                self._client.get_collections()
                self._using_qdrant = True
                log.info("Connected to Qdrant at %s", url)
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "Qdrant unreachable at %s (%s); using in-memory fallback",
                    url,
                    exc,
                )
                self._client = None

        # --- In-memory fallback store -------------------------------------
        # Each entry: {"id": str, "vector": list[float], "payload": dict}
        self._mem_store: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # Collection bootstrapping (lazy, on first write)
    # ------------------------------------------------------------------
    def _ensure_collection(self, dim: int) -> None:
        """Create the Qdrant collection if it does not already exist."""
        if not self._using_qdrant:
            return
        try:
            info = self._client.get_collection(self._collection)
            # Collection exists — nothing to do.
            log.debug("Collection %r already exists (points=%s)", self._collection, info.points_count)
        except Exception:  # noqa: BLE001
            log.info("Creating Qdrant collection %r (dim=%d)", self._collection, dim)
            self._client.create_collection(
                collection_name=self._collection,
                vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
            )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def store(
        self,
        role: str,
        text: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Store a text entry with its embedding.

        Parameters
        ----------
        role : str
            Who produced this text (e.g. ``"user"``, ``"assistant"``,
            ``"system"``).
        text : str
            The content to embed and store.
        metadata : dict, optional
            Arbitrary key/value metadata to attach to the point.

        Returns
        -------
        str
            The unique ID assigned to the stored point.
        """
        point_id = uuid.uuid4().hex
        vector = self._embed_fn(text)

        if self._vector_size is None:
            self._vector_size = len(vector)

        payload: dict[str, Any] = {
            "text": text,
            "role": role,
            "timestamp": time.time(),
        }
        if metadata:
            payload["metadata"] = metadata

        with self._lock:
            if self._using_qdrant:
                try:
                    self._ensure_collection(len(vector))
                    self._client.upsert(
                        collection_name=self._collection,
                        points=[
                            PointStruct(
                                id=point_id,
                                vector=vector,
                                payload=payload,
                            )
                        ],
                    )
                    log.debug("Stored point %s in Qdrant", point_id)
                    return point_id
                except Exception as exc:  # noqa: BLE001
                    log.warning(
                        "Qdrant upsert failed (%s); storing in-memory", exc
                    )
            # In-memory fallback
            self._mem_store.append(
                {"id": point_id, "vector": vector, "payload": payload}
            )
            log.debug("Stored point %s in-memory (total=%d)", point_id, len(self._mem_store))
        return point_id

    def search(
        self,
        query: str,
        k: int = 5,
        *,
        role_filter: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Retrieve the *k* most similar entries to *query*.

        Parameters
        ----------
        query : str
            The search query to embed and compare against stored entries.
        k : int
            Number of results to return.
        role_filter : str, optional
            If provided, restrict results to entries with this role.

        Returns
        -------
        list[dict]
            Each dict contains ``id``, ``text``, ``role``, ``score``,
            ``timestamp``, and ``metadata``.
        """
        query_vec = self._embed_fn(query)

        with self._lock:
            if self._using_qdrant:
                try:
                    qfilter = None
                    if role_filter:
                        qfilter = Filter(
                            must=[
                                FieldCondition(
                                    key="role",
                                    match=MatchValue(value=role_filter),
                                )
                            ]
                        )
                    hits = self._client.query_points(
                        collection_name=self._collection,
                        query=query_vec,
                        limit=k,
                        query_filter=qfilter,
                    ).points
                    return [
                        {
                            "id": str(hit.id),
                            "text": hit.payload.get("text", ""),
                            "role": hit.payload.get("role", ""),
                            "score": hit.score,
                            "timestamp": hit.payload.get("timestamp", 0),
                            "metadata": hit.payload.get("metadata"),
                        }
                        for hit in hits
                    ]
                except Exception as exc:  # noqa: BLE001
                    log.warning("Qdrant search failed (%s); searching in-memory", exc)

            # In-memory fallback: brute-force cosine similarity
            return self._mem_search(query_vec, k, role_filter)

    def delete(self, ids: Sequence[str]) -> int:
        """Delete entries by their IDs.

        Parameters
        ----------
        ids : sequence of str
            Point IDs to delete.

        Returns
        -------
        int
            Number of entries actually deleted.
        """
        if not ids:
            return 0
        id_set = set(ids)

        with self._lock:
            if self._using_qdrant:
                try:
                    self._client.delete(
                        collection_name=self._collection,
                        points_selector=list(id_set),
                    )
                    log.debug("Deleted %d points from Qdrant", len(id_set))
                    return len(id_set)
                except Exception as exc:  # noqa: BLE001
                    log.warning("Qdrant delete failed (%s); deleting from in-memory", exc)

            # In-memory fallback
            before = len(self._mem_store)
            self._mem_store = [e for e in self._mem_store if e["id"] not in id_set]
            removed = before - len(self._mem_store)
            log.debug("Deleted %d points from in-memory store", removed)
            return removed

    def clear(self) -> None:
        """Remove all entries from the memory store."""
        with self._lock:
            if self._using_qdrant:
                try:
                    self._client.delete_collection(self._collection)
                    log.info("Cleared Qdrant collection %r", self._collection)
                except Exception as exc:  # noqa: BLE001
                    log.warning("Qdrant clear failed (%s)", exc)

            self._mem_store.clear()
            log.debug("In-memory store cleared")

    def health_check(self) -> tuple[bool, str]:
        """Check whether the memory backend is healthy.

        Returns
        -------
        tuple[bool, str]
            ``(True, "qdrant:ok")`` / ``(True, "in-memory:ok")`` on success,
            ``(False, "<reason>")`` on failure.
        """
        with self._lock:
            if self._using_qdrant:
                try:
                    self._client.get_collections()
                    return True, "qdrant:ok"
                except Exception as exc:  # noqa: BLE001
                    return False, f"qdrant:unreachable ({exc})"
            # In-memory is always "healthy"
            return True, f"in-memory:ok (entries={len(self._mem_store)})"

    # ------------------------------------------------------------------
    # In-memory cosine similarity search
    # ------------------------------------------------------------------
    def _mem_search(
        self,
        query_vec: list[float],
        k: int,
        role_filter: Optional[str],
    ) -> list[dict[str, Any]]:
        """Brute-force cosine similarity over the in-memory store."""
        scored: list[tuple[float, dict]] = []
        for entry in self._mem_store:
            if role_filter and entry["payload"].get("role") != role_filter:
                continue
            sim = _cosine_similarity(query_vec, entry["vector"])
            scored.append((sim, entry))

        scored.sort(key=lambda t: t[0], reverse=True)

        return [
            {
                "id": entry["id"],
                "text": entry["payload"].get("text", ""),
                "role": entry["payload"].get("role", ""),
                "score": round(score, 6),
                "timestamp": entry["payload"].get("timestamp", 0),
                "metadata": entry["payload"].get("metadata"),
            }
            for score, entry in scored[:k]
        ]

    # ------------------------------------------------------------------
    # Dunder helpers
    # ------------------------------------------------------------------
    def __len__(self) -> int:
        """Return the number of entries (in-memory count; Qdrant may differ)."""
        with self._lock:
            if self._using_qdrant:
                try:
                    info = self._client.get_collection(self._collection)
                    return info.points_count or 0
                except Exception:  # noqa: BLE001
                    pass
            return len(self._mem_store)

    def __repr__(self) -> str:
        backend = "qdrant" if self._using_qdrant else "in-memory"
        return f"<QdrantMemory backend={backend} collection={self._collection!r}>"


# ---------------------------------------------------------------------------
# Utility: cosine similarity (no numpy dependency)
# ---------------------------------------------------------------------------
def _cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two vectors without numpy."""
    if len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)
