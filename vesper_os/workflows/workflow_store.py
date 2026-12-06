"""JSON-backed persistence for recorded workflows."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from .models import WorkflowPlan

log = logging.getLogger("vesper_os.workflow_store")

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(name: str) -> str:
    slug = _SLUG_RE.sub("_", name.strip().lower()).strip("_")
    return slug or "workflow"


class WorkflowStore:
    """One JSON file per workflow, keyed by a slug of its name."""

    def __init__(self, store_dir: str | Path):
        self.store_dir = Path(store_dir).expanduser()
        self.store_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, name_or_slug: str) -> Path:
        return self.store_dir / f"{slugify(name_or_slug)}.json"

    def save(self, plan: WorkflowPlan) -> Path:
        path = self._path(plan.name)
        path.write_text(json.dumps(plan.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        return path

    def load(self, name_or_slug: str) -> WorkflowPlan | None:
        path = self._path(name_or_slug)
        if not path.exists():
            return None
        try:
            return WorkflowPlan.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except Exception as e:  # noqa: BLE001
            log.warning("workflow file unreadable %s: %s", path, e)
            return None

    def delete(self, name_or_slug: str) -> bool:
        path = self._path(name_or_slug)
        if not path.exists():
            return False
        path.unlink()
        return True

    def list_workflows(self) -> list[WorkflowPlan]:
        out = []
        for path in sorted(self.store_dir.glob("*.json")):
            try:
                out.append(WorkflowPlan.from_dict(json.loads(path.read_text(encoding="utf-8"))))
            except Exception as e:  # noqa: BLE001
                log.debug("skipping unreadable workflow file %s: %s", path, e)
        return out

    def exists(self, name_or_slug: str) -> bool:
        return self._path(name_or_slug).exists()
