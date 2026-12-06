"""Permission Center for risky Vesper actions.

The center is intentionally small and local-first: it records skill/action
decisions in JSON, supports dry-run previews, and never executes anything by
itself. Callers ask for a decision before doing risky work.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

log = logging.getLogger("vesper_os.permissions")

RiskLevel = Literal["low", "medium", "high", "critical"]
PermissionMode = Literal[
    "ask_every_time",
    "allow_once",
    "always_allow_for_this_skill",
    "deny",
    "dry_run_only",
]


@dataclass
class PermissionRequest:
    action_name: str
    skill_name: str
    risk_level: RiskLevel
    reason: str
    target: str = ""
    preview: str = ""
    rollback_plan: str = ""
    metadata: dict = field(default_factory=dict)


@dataclass
class PermissionDecision:
    allowed: bool
    mode: PermissionMode
    dry_run: bool = False
    reason: str = ""


class PermissionCenter:
    """Local JSON-backed permission firewall.

    Defaults are conservative: low-risk actions pass, medium/high/critical
    actions become dry-run unless the user has explicitly allowed the skill.
    """

    def __init__(self, store_path: str | Path, default_mode: PermissionMode = "ask_every_time"):
        self.store_path = Path(store_path).expanduser()
        self.default_mode: PermissionMode = default_mode
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        self._data = self._load()

    def _load(self) -> dict:
        if not self.store_path.exists():
            return {"version": 1, "rules": {}, "audit": []}
        try:
            data = json.loads(self.store_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("version", 1)
                data.setdefault("rules", {})
                data.setdefault("audit", [])
                return data
        except Exception as e:  # noqa: BLE001
            log.warning("permission store unreadable: %s", e)
        return {"version": 1, "rules": {}, "audit": []}

    def _save(self) -> None:
        self.store_path.write_text(
            json.dumps(self._data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def set_rule(self, skill_name: str, action_name: str, mode: PermissionMode) -> None:
        key = self._key(skill_name, action_name)
        self._data.setdefault("rules", {})[key] = {
            "skill_name": skill_name,
            "action_name": action_name,
            "mode": mode,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }
        self._save()

    def check(self, request: PermissionRequest) -> PermissionDecision:
        key = self._key(request.skill_name, request.action_name)
        mode = self._data.get("rules", {}).get(key, {}).get("mode", self.default_mode)

        if mode == "always_allow_for_this_skill":
            decision = PermissionDecision(True, mode, False, "Allowed by saved skill rule.")
        elif mode == "allow_once":
            decision = PermissionDecision(True, mode, False, "Allowed once by saved rule.")
            self._data.get("rules", {}).pop(key, None)
        elif mode == "deny":
            decision = PermissionDecision(False, mode, False, "Denied by saved rule.")
        elif mode == "dry_run_only":
            decision = PermissionDecision(False, mode, True, "Dry-run only by saved rule.")
        elif request.risk_level == "low":
            decision = PermissionDecision(True, mode, False, "Low-risk action allowed.")
        else:
            decision = PermissionDecision(False, mode, True, "Needs approval; dry-run preview only.")

        self._audit(request, decision)
        return decision

    def explain_request(self, request: PermissionRequest) -> str:
        lines = [
            "Permission request",
            f"- Skill: {request.skill_name}",
            f"- Action: {request.action_name}",
            f"- Risk: {request.risk_level}",
            f"- Reason: {request.reason}",
        ]
        if request.target:
            lines.append(f"- Target: {request.target}")
        if request.preview:
            lines.append(f"- Preview: {request.preview}")
        if request.rollback_plan:
            lines.append(f"- Rollback: {request.rollback_plan}")
        return "\n".join(lines)

    def _audit(self, request: PermissionRequest, decision: PermissionDecision) -> None:
        audit = self._data.setdefault("audit", [])
        audit.append(
            {
                "ts": datetime.now().isoformat(timespec="seconds"),
                "request": asdict(request),
                "decision": asdict(decision),
            }
        )
        del audit[:-200]
        self._save()

    @staticmethod
    def _key(skill_name: str, action_name: str) -> str:
        return f"{skill_name.strip().lower()}::{action_name.strip().lower()}"
