"""Persistent services behind Vesper's flagship desktop/mobile experiences."""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import threading
import time
import uuid
from collections import Counter
from pathlib import Path


class JsonStore:
    def __init__(self, path: Path, default):
        self.path, self.default, self.lock = path, default, threading.RLock()
        path.parent.mkdir(parents=True, exist_ok=True)

    def read(self):
        with self.lock:
            try: return json.loads(self.path.read_text(encoding="utf-8"))
            except Exception: return json.loads(json.dumps(self.default))

    def write(self, value):
        with self.lock:
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)


class IDEAwareness:
    """Best-effort editor/project state without requiring a vendor extension."""
    def __init__(self, root: Path): self.root = root.resolve()

    def snapshot(self) -> dict:
        native = self._native_context()
        recent = []
        cutoff = time.time() - 3600
        ignored = {".git", "node_modules", "dist", "build", "venv", "runtime"}
        try:
            for path in self.root.rglob("*"):
                if any(part in ignored for part in path.parts) or not path.is_file(): continue
                try:
                    stamp = path.stat().st_mtime
                    if stamp >= cutoff: recent.append({"path": str(path.relative_to(self.root)), "modified": stamp})
                except OSError: pass
        except OSError: pass
        recent.sort(key=lambda x: x["modified"], reverse=True)
        processes = []
        try:
            raw = subprocess.run(["powershell", "-NoProfile", "-Command",
                "Get-CimInstance Win32_Process | Where-Object {$_.Name -match 'code|cursor|studio|idea|node|python|java|gradle'} | Select-Object Name,ProcessId,CommandLine | ConvertTo-Json -Compress"],
                capture_output=True, text=True, timeout=5).stdout.strip()
            parsed = json.loads(raw) if raw else []
            processes = parsed if isinstance(parsed, list) else [parsed]
        except Exception: pass
        selected = (native.get("editor") or {}).get("relative_path", "") if native else ""
        return {"recent_files": recent[:30], "likely_selected_file": selected or (recent[0]["path"] if recent else ""),
                "developer_processes": processes[:30], "native": native, "captured_at": time.time()}

    def _native_context(self) -> dict:
        path = self.root / "data" / "action_mode" / "ide_context.json"
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            age = time.time() - float(value.get("captured_at", 0))
            value["stale"] = age > 30
            value["age_seconds"] = round(max(age, 0), 1)
            return value
        except Exception:
            return {}


class MeetingCopilot:
    def __init__(self, data: Path): self.store = JsonStore(data / "meetings.json", {"meetings": {}})

    def start(self, title="Meeting") -> dict:
        db = self.store.read(); mid = uuid.uuid4().hex[:12]
        item = {"id": mid, "title": title, "status": "recording", "started_at": time.time(), "transcript": []}
        db["meetings"][mid] = item; self.store.write(db); return item

    def append(self, mid: str, text: str, speaker="Unknown") -> dict:
        db = self.store.read(); item = db["meetings"].get(mid)
        if not item or item["status"] != "recording": raise ValueError("Active meeting not found")
        item["transcript"].append({"speaker": speaker, "text": text.strip(), "at": time.time()}); self.store.write(db); return item

    def finish(self, mid: str) -> dict:
        db = self.store.read(); item = db["meetings"].get(mid)
        if not item: raise ValueError("Meeting not found")
        lines = [x["text"] for x in item["transcript"] if x.get("text")]
        actions = [x for x in lines if re.search(r"\b(todo|action|will|need to|follow up|deadline|karna|karega|karunga)\b", x, re.I)]
        item.update(status="completed", ended_at=time.time(), summary=" ".join(lines[:8])[:2500], action_items=actions[:20])
        self.store.write(db); return item

    def list(self): return sorted(self.store.read()["meetings"].values(), key=lambda x: x["started_at"], reverse=True)


class WorkflowLearner:
    def __init__(self, data: Path): self.store = JsonStore(data / "learned_workflows.json", {"observations": [], "skills": []})

    def observe(self, name: str, actions: list[dict]) -> dict:
        db = self.store.read(); signature = "|".join(f'{a.get("action")}:{a.get("payload", {}).get("command", a.get("payload", {}).get("path", ""))}' for a in actions)
        obs = {"id": uuid.uuid4().hex[:10], "name": name, "signature": signature, "actions": actions, "at": time.time()}
        db["observations"].append(obs); count = sum(x["signature"] == signature for x in db["observations"])
        if count >= 3 and not any(x["signature"] == signature for x in db["skills"]):
            db["skills"].append({"id": uuid.uuid4().hex[:10], "name": name, "signature": signature,
                                 "actions": actions, "status": "suggested", "seen": count})
        self.store.write(db); return {"observation": obs, "repeat_count": count, "suggested": count >= 3}

    def state(self): return self.store.read()


class ContinuityService:
    def __init__(self, data: Path): self.store = JsonStore(data / "devices.json", {"pair_codes": {}, "devices": {}, "handoffs": []})

    def create_code(self) -> dict:
        db = self.store.read(); code = f"{secrets.randbelow(1000000):06d}"
        db["pair_codes"][code] = time.time() + 300; self.store.write(db); return {"code": code, "expires_in": 300}

    def pair(self, code: str, name: str) -> dict:
        db = self.store.read(); expiry = db["pair_codes"].pop(code, 0)
        if expiry < time.time(): self.store.write(db); raise ValueError("Pairing code is invalid or expired")
        did, token = uuid.uuid4().hex[:12], secrets.token_urlsafe(32)
        item = {"id": did, "name": name, "token": token, "paired_at": time.time(), "last_seen": time.time()}
        db["devices"][did] = item; self.store.write(db); return item

    def handoff(self, device_id: str, context: dict) -> dict:
        db = self.store.read()
        if device_id not in db["devices"]: raise ValueError("Device is not paired")
        item = {"id": uuid.uuid4().hex[:12], "device_id": device_id, "context": context, "at": time.time()}
        db["handoffs"].append(item); db["handoffs"] = db["handoffs"][-100:]; self.store.write(db); return item

    def state(self) -> dict:
        db = self.store.read()
        return {"devices": [{k: v for k, v in x.items() if k != "token"} for x in db["devices"].values()],
                "handoffs": db["handoffs"][-20:]}


class ProactiveEngine:
    def __init__(self, root: Path, data: Path):
        self.root, self.store = root, JsonStore(data / "proactive.json", {"enabled": False, "alerts": [], "seen": {}})

    def configure(self, enabled: bool) -> dict:
        db = self.store.read(); db["enabled"] = enabled; self.store.write(db); return db

    def scan(self) -> dict:
        db = self.store.read()
        if not db["enabled"]: return db
        candidates = []
        try:
            status = subprocess.run(["git", "status", "--porcelain"], cwd=self.root, capture_output=True, text=True, timeout=3).stdout
            if len(status.splitlines()) > 100: candidates.append(("large_worktree", "More than 100 files are changed; consider checkpointing or cleaning generated files."))
        except Exception: pass
        for log in list(self.root.glob("*.log"))[:20]:
            try:
                tail = log.read_text(encoding="utf-8", errors="ignore")[-8000:]
                if re.search(r"\b(fatal|traceback|unhandled|out of memory)\b", tail, re.I): candidates.append((f"error:{log.name}", f"Critical-looking error detected in {log.name}."))
            except OSError: pass
        for key, message in candidates:
            if time.time() - db["seen"].get(key, 0) > 3600:
                db["alerts"].append({"id": uuid.uuid4().hex[:10], "kind": key, "message": message, "at": time.time(), "status": "new"}); db["seen"][key] = time.time()
        db["alerts"] = db["alerts"][-100:]; self.store.write(db); return db


class FlagshipServices:
    def __init__(self, root: Path):
        data = root / "data" / "flagship"
        self.ide = IDEAwareness(root); self.meetings = MeetingCopilot(data)
        self.workflows = WorkflowLearner(data); self.continuity = ContinuityService(data)
        self.proactive = ProactiveEngine(root, data)
