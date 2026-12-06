"""Vesper Forge: the self-learning coding loop.

Learn concept -> implement -> run/test -> get error -> debug -> fix -> save
lesson -> reuse that lesson next time. Vesper does not modify any model's
weights; this package is an external memory/retrieval layer (SQLite + JSONL)
that future coding tasks can query for relevant past experience.
"""

from __future__ import annotations

from .forge import Forge
from .models import CodingRecord, ErrorLesson
from .storage import LearningStore

__all__ = ["Forge", "CodingRecord", "ErrorLesson", "LearningStore"]
