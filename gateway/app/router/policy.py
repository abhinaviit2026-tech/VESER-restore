"""
Routing policy — typed, cached view over `config.yaml`.

Owns parsing/validation of the routing file so `router.py` works with structured
objects, not raw dicts. Reloadable at runtime (`reload()`) so ops can retune
routing by editing the YAML and hitting an admin endpoint — no redeploy.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from app.core.config import settings


@dataclass(frozen=True)
class Candidate:
    provider: str
    model: str
    quality: float = 0.7
    required_features: tuple[str, ...] = ()


@dataclass
class ModeSpec:
    only: tuple[str, ...] = ()          # restrict to these providers
    prefer: tuple[str, ...] = ()        # soft boost (ordering tie-break)
    weights: dict[str, float] = field(default_factory=dict)


@dataclass
class Policy:
    weights: dict[str, float]
    long_context_threshold: int
    half_open_penalty: float
    tasks: dict[str, list[Candidate]]
    modes: dict[str, ModeSpec]

    def candidates(self, task: str) -> list[Candidate]:
        # Unknown tasks fall back to casual chat so routing never hard-fails.
        return self.tasks.get(task) or self.tasks.get("chat", [])

    def mode(self, name: str) -> ModeSpec:
        return self.modes.get(name, ModeSpec())

    def weights_for(self, mode: str) -> dict[str, float]:
        m = self.mode(mode)
        return {**self.weights, **m.weights} if m.weights else dict(self.weights)


def _parse(raw: dict) -> Policy:
    tasks: dict[str, list[Candidate]] = {}
    for task, cands in (raw.get("tasks") or {}).items():
        parsed: list[Candidate] = []
        for c in cands:
            parsed.append(Candidate(
                provider=c["provider"], model=c["model"],
                quality=float(c.get("quality", 0.7)),
                required_features=tuple(c.get("features", [])),
            ))
        tasks[task] = parsed

    modes: dict[str, ModeSpec] = {}
    for name, spec in (raw.get("modes") or {}).items():
        spec = spec or {}
        modes[name] = ModeSpec(
            only=tuple(spec.get("only", [])),
            prefer=tuple(spec.get("prefer", [])),
            weights={k: float(v) for k, v in (spec.get("weights") or {}).items()},
        )

    return Policy(
        weights={k: float(v) for k, v in (raw.get("weights") or {}).items()},
        long_context_threshold=int(raw.get("long_context_threshold", 16000)),
        half_open_penalty=float(raw.get("half_open_penalty", 0.5)),
        tasks=tasks,
        modes=modes,
    )


_cache: Policy | None = None


def load_policy(path: str | None = None) -> Policy:
    global _cache
    if _cache is None:
        _cache = reload_policy(path)
    return _cache


def reload_policy(path: str | None = None) -> Policy:
    global _cache
    p = Path(path or settings.routing_config_path)
    raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    _cache = _parse(raw)
    return _cache
