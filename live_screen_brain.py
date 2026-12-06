"""Local, approval-gated context and action engine for Vesper's desktop UI."""
from __future__ import annotations

import ctypes
import io
import json
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path


class LiveScreenBrain:
    """Collects cheap desktop/project context and executes only approved actions."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.data = self.root / "data" / "action_mode"
        self.backups = self.data / "backups"
        self.memory_file = self.data / "memory.json"
        self.timeline_file = self.data / "timeline.jsonl"
        self.pending: dict[str, dict] = {}
        self.lock = threading.RLock()
        self.data.mkdir(parents=True, exist_ok=True)
        self.backups.mkdir(parents=True, exist_ok=True)

    def _active_window(self) -> dict:
        if os.name != "nt":
            return {"title": "", "pid": None}
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return {"title": title.value, "pid": pid.value, "hwnd": int(hwnd)}

    def _git(self) -> dict:
        def run(*args):
            return subprocess.run(["git", *args], cwd=self.root, capture_output=True,
                                  text=True, timeout=3, encoding="utf-8", errors="replace").stdout.strip()
        try:
            return {"branch": run("branch", "--show-current"),
                    "changes": run("status", "--short").splitlines()[:50]}
        except Exception:
            return {"branch": "", "changes": []}

    def _ui_tree(self, hwnd: int | None) -> list[dict]:
        """Prefer Windows UI Automation; remain useful when optional pywinauto is absent."""
        if not hwnd:
            return []
        result: list[dict] = []
        done = threading.Event()

        def collect() -> None:
            try:
                from pywinauto import Desktop
                win = Desktop(backend="uia").window(handle=hwnd)
                # UIA can stall indefinitely on Chromium/3D canvases. Keep it isolated from the
                # bridge request and cap the amount of UI material we retain.
                result.extend(
                    {"type": x.element_info.control_type, "name": x.element_info.name}
                    for x in win.descendants()[:120] if x.element_info.name
                )
            except Exception:
                pass
            finally:
                done.set()

        threading.Thread(target=collect, daemon=True, name="vesper-ui-scan").start()
        done.wait(2.5)
        return result[:120]

    def context(self) -> dict:
        window = self._active_window()
        memory = self._read_memory()
        return {"captured_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "window": window,
                "ui_tree": self._ui_tree(window.get("hwnd")), "project": str(self.root),
                "git": self._git(), "last_step": memory.get("last_step", ""),
                "resume_note": memory.get("resume_note", ""), "pending": list(self.pending.values())}

    def _capture_png(self) -> bytes:
        """Capture the primary desktop without depending on the heavy voice/monolith runtime."""
        try:
            import mss
            from PIL import Image
            with mss.mss() as sct:
                frame = sct.grab(sct.monitors[1])
                image = Image.frombytes("RGB", frame.size, frame.bgra, "raw", "BGRX")
                output = io.BytesIO()
                image.save(output, format="PNG", optimize=True)
                return output.getvalue()
        except Exception:
            import pyautogui
            output = io.BytesIO()
            pyautogui.screenshot().save(output, format="PNG")
            return output.getvalue()

    def analyze_screen(self, question: str) -> str:
        """Read the current desktop through the configured Gemini Live model only."""
        from vesper_live import analyze_screen_live
        return analyze_screen_live(question)

    def propose(self, action: str, payload: dict, risk: str = "reversible") -> dict:
        if risk not in {"reversible", "risky"}:
            raise ValueError("Actions must be reversible or risky")
        item = {"id": uuid.uuid4().hex[:12], "action": action, "payload": payload,
                "risk": risk, "status": "pending", "created_at": time.time()}
        with self.lock:
            self.pending[item["id"]] = item
        return item

    def approve(self, action_id: str, confirmation: str = "") -> dict:
        with self.lock:
            item = self.pending.get(action_id)
        if not item:
            raise ValueError("Action is missing or already handled")
        if item["risk"] == "risky" and confirmation.strip() != f"CONFIRM {action_id}":
            raise ValueError(f"Type CONFIRM {action_id} exactly")
        result = self._execute(item)
        item.update(status="completed", result=result, completed_at=time.time())
        self._record(item)
        with self.lock:
            self.pending.pop(action_id, None)
        return item

    def reject(self, action_id: str) -> bool:
        with self.lock:
            item = self.pending.pop(action_id, None)
        if item:
            item.update(status="rejected", completed_at=time.time()); self._record(item)
        return bool(item)

    def _safe_path(self, value: str) -> Path:
        path = (self.root / value).resolve() if not Path(value).is_absolute() else Path(value).resolve()
        if self.root != path and self.root not in path.parents:
            raise ValueError("File action is outside the Vesper workspace")
        return path

    def _execute(self, item: dict) -> dict:
        payload, action = item["payload"], item["action"]
        if action == "edit_file":
            path = self._safe_path(payload["path"]); existed = path.exists(); old = path.read_bytes() if existed else b""
            backup = self.backups / f'{item["id"]}.bin'; backup.write_bytes(old)
            path.parent.mkdir(parents=True, exist_ok=True); path.write_text(payload["content"], encoding="utf-8")
            return {"path": str(path), "backup": str(backup), "existed": existed}
        if action == "command":
            done = subprocess.run(payload["command"], cwd=self._safe_path(payload.get("cwd", ".")),
                                  shell=True, capture_output=True, text=True, timeout=int(payload.get("timeout", 120)))
            return {"exit_code": done.returncode, "stdout": done.stdout[-12000:], "stderr": done.stderr[-12000:]}
        if action == "forge_repair":
            from vesper_os.forge.forge import Forge
            target = self._safe_path(payload["target_file"]); existed = target.exists()
            backup = self.backups / f'{item["id"]}.bin'; backup.write_bytes(target.read_bytes() if existed else b"")
            forge = Forge(self.root / "runtime")
            session = forge.tracker.start(payload.get("task") or "Repair failing build")
            outcome = forge.repair_loop.run(session, payload["command"], target_file=target,
                                            cwd=str(self._safe_path(payload.get("cwd", "."))))
            return {"path": str(target), "backup": str(backup), "existed": existed,
                    "success": outcome.success, "status": outcome.final_status,
                    "attempts": [{"iteration": a.iteration, "error": a.error_signature,
                                  "fix_applied": a.fix_applied, "summary": a.fix_summary,
                                  "output": a.command_output[-4000:]} for a in outcome.attempts]}
        raise ValueError(f"Unsupported action: {action}")

    def rollback(self, action_id: str) -> dict:
        events = [json.loads(x) for x in self.timeline_file.read_text(encoding="utf-8").splitlines()] if self.timeline_file.exists() else []
        event = next((x for x in reversed(events) if x.get("id") == action_id), None)
        if not event or event.get("action") not in {"edit_file", "forge_repair"}: raise ValueError("No reversible file edit found")
        result = event["result"]; path = self._safe_path(result["path"]); backup = Path(result["backup"])
        if result.get("existed"): path.write_bytes(backup.read_bytes())
        elif path.exists(): path.unlink()
        rolled = {"id": uuid.uuid4().hex[:12], "action": "rollback", "rolled_back": action_id,
                  "status": "completed", "completed_at": time.time(), "result": {"path": str(path)}}
        self._record(rolled); return rolled

    def remember(self, last_step: str, resume_note: str = "") -> dict:
        data = {"last_step": last_step, "resume_note": resume_note, "updated_at": time.time()}
        self.memory_file.write_text(json.dumps(data, indent=2), encoding="utf-8"); return data

    def _read_memory(self) -> dict:
        try: return json.loads(self.memory_file.read_text(encoding="utf-8"))
        except Exception: return {}

    def timeline(self, limit: int = 50) -> list[dict]:
        try: return [json.loads(x) for x in self.timeline_file.read_text(encoding="utf-8").splitlines()][-limit:][::-1]
        except Exception: return []

    def _record(self, event: dict):
        with self.timeline_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        self.remember(f'{event.get("action")} {event.get("status")}', event.get("payload", {}).get("path", ""))
