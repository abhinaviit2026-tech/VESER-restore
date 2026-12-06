"""Skill registry for Vesper's plugin-style capabilities."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Callable

log = logging.getLogger("vesper_os.skill_registry")


@dataclass
class SkillManifest:
    name: str
    description: str
    command_patterns: list[str]
    permissions_required: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    enabled: bool = True
    config: dict = field(default_factory=dict)
    ui: dict = field(default_factory=dict)


@dataclass
class SkillMatch:
    skill: SkillManifest
    confidence: float
    groups: dict = field(default_factory=dict)


class SkillRegistry:
    def __init__(self):
        self._skills: dict[str, SkillManifest] = {}
        self._handlers: dict[str, Callable] = {}

    def register(self, manifest: SkillManifest, handler: Callable | None = None) -> None:
        if manifest.name in self._skills:
            log.info("Replacing skill manifest: %s", manifest.name)
        self._skills[manifest.name] = manifest
        if handler:
            self._handlers[manifest.name] = handler

    def enable(self, name: str, enabled: bool = True) -> None:
        self._skills[name].enabled = enabled

    def list_skills(self) -> list[SkillManifest]:
        return sorted(self._skills.values(), key=lambda s: s.name)

    def match(self, utterance: str) -> SkillMatch | None:
        text = utterance.strip()
        best: SkillMatch | None = None
        for skill in self._skills.values():
            if not skill.enabled:
                continue
            for pattern in skill.command_patterns:
                m = re.search(pattern, text, flags=re.I)
                if not m:
                    continue
                score = 1.0 if m.group(0).strip().lower() == text.lower() else 0.72
                groups = m.groupdict() if m.groupdict() else {"match": m.group(0)}
                candidate = SkillMatch(skill, score, groups)
                if best is None or candidate.confidence > best.confidence:
                    best = candidate
        return best

    def dispatch(self, utterance: str):
        match = self.match(utterance)
        if not match:
            return None
        handler = self._handlers.get(match.skill.name)
        if not handler:
            return None
        return handler(utterance, match)
