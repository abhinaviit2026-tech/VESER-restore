"""Persistent personal continuity, reflection, and read-only system awareness.

This module deliberately models *continuity*, not consciousness.  It gives Vesper
an auditable observation -> memory -> reflection -> suggestion loop while all
state-changing desktop/file actions continue through the existing approval layer.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path

from vesper_voice_profiles import DEFAULT_VOICE_OUTPUT, VOICE_OUTPUTS

try:
    import psutil
except ImportError:  # graceful reduced-awareness mode
    psutil = None


class ContinuityCore:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.data = self.root / "data" / "continuity_core"
        self.data.mkdir(parents=True, exist_ok=True)
        self.state_path = self.data / "state.json"
        self.events_path = self.data / "events.jsonl"
        self.lock = threading.RLock()
        self._telemetry_cache = ({}, 0.0)
        self._state = self._load_state()
        self.start_session()

    @staticmethod
    def _default_state():
        return {
            "version": 1,
            "profile": {"turns": 0, "avg_words": 0.0, "hinglish_turns": 0,
                        "topics": {}, "preferences": {}},
            "pins": [], "open_loops": [], "reflections": [], "sessions": [],
            "settings": {"remember_context": True, "proactive_reflection": True,
                         "voice_output": DEFAULT_VOICE_OUTPUT},
        }

    def _load_state(self):
        try:
            value = json.loads(self.state_path.read_text(encoding="utf-8"))
            base = self._default_state(); base.update(value)
            base["profile"] = {**self._default_state()["profile"], **value.get("profile", {})}
            base["settings"] = {**self._default_state()["settings"], **value.get("settings", {})}
            return base
        except Exception:
            return self._default_state()

    def _save(self):
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.state_path)

    @staticmethod
    def _redact(text: str) -> str:
        """Do not turn continuity into an accidental credential vault."""
        value = str(text or "")[:20000]
        patterns = [
            (r"(?i)(api[_ -]?key|token|password|passwd|secret)\s*[:=]\s*[^\s,;]+", r"\1=[REDACTED]"),
            (r"\b(?:sk_|ghp_|github_pat_)[A-Za-z0-9_-]{12,}\b|\bAIza[A-Za-z0-9_-]{20,}\b", "[REDACTED_KEY]"),
            (r"(?i)\b(otp|one.?time.?password)\s*(?:is|:|=)?\s*\d{4,8}\b", r"\1 [REDACTED]"),
        ]
        for pattern, replacement in patterns:
            value = re.sub(pattern, replacement, value)
        return value

    def _append_event(self, event: dict):
        with self.events_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")

    def _read_events(self, limit=2000):
        try:
            lines = self.events_path.read_text(encoding="utf-8").splitlines()
            if limit is not None:
                lines = lines[-limit:]
            return [json.loads(line) for line in lines if line.strip()]
        except Exception:
            return []

    def start_session(self):
        with self.lock:
            now = time.time(); sessions = self._state["sessions"]
            if sessions and sessions[-1].get("status") == "active":
                sessions[-1].update(status="interrupted", ended_at=now)
            session = {"id": uuid.uuid4().hex[:12], "started_at": now, "status": "active"}
            sessions.append(session); self._state["sessions"] = sessions[-100:]; self._save()
            self.session_id = session["id"]
            self.observe("system", "Vesper session started", kind="session")
            return session

    def end_session(self):
        with self.lock:
            for item in reversed(self._state["sessions"]):
                if item["id"] == self.session_id:
                    item.update(status="completed", ended_at=time.time()); break
            self._save()

    def observe(self, role: str, text: str, *, kind="conversation", metadata=None):
        if not self._state["settings"].get("remember_context", True) and kind == "conversation":
            return None
        clean = self._redact(text).strip()
        if not clean:
            return None
        with self.lock:
            recent = self._read_events(3)
            if recent and recent[-1].get("role") == role and recent[-1].get("text") == clean \
                    and time.time() - recent[-1].get("at", 0) < 2:
                return recent[-1]
            event = {"id": uuid.uuid4().hex[:12], "session_id": self.session_id,
                     "at": time.time(), "iso": datetime.now().isoformat(timespec="seconds"),
                     "role": role, "kind": kind, "text": clean,
                     "metadata": metadata or {}}
            self._append_event(event)
            if role == "user":
                self._learn_style(clean)
                if kind in {"conversation", "command"}:
                    self._state["open_loops"].append({"id": event["id"], "request": clean[:500],
                                                       "created_at": event["at"], "status": "pending"})
                    self._state["open_loops"] = self._state["open_loops"][-100:]
            elif role in {"assistant", "result"}:
                self._close_latest_loop(clean)
            self._save()
            return event

    def _learn_style(self, text):
        profile = self._state["profile"]; words = re.findall(r"[\w']+", text.lower())
        turns = int(profile.get("turns", 0)) + 1
        profile["avg_words"] = round(((profile.get("avg_words", 0) * (turns - 1)) + len(words)) / turns, 1)
        profile["turns"] = turns
        if re.search(r"\b(kya|kyu|kaise|bhai|mujhe|mera|mere|kr|kar|nhi|hai|hn|aur|yaad|dimag)\b", text, re.I):
            profile["hinglish_turns"] = int(profile.get("hinglish_turns", 0)) + 1
        stop = {"this","that","with","from","have","what","your","mere","mera","mujhe","kya","aur","kar","hai","the","and","for","you","vesper"}
        topics = Counter(profile.get("topics", {}))
        topics.update(w for w in words if len(w) > 3 and w not in stop)
        profile["topics"] = dict(topics.most_common(30))
        ratio = profile["hinglish_turns"] / max(turns, 1)
        profile["preferences"] = {
            "language": "Hinglish" if ratio >= .35 else "English/Hinglish",
            "response_style": "concise" if profile["avg_words"] < 24 else "detailed",
            "initiative": "suggest-first, actions-after-approval",
        }

    def _close_latest_loop(self, result):
        outcome = "failed" if re.search(r"\b(fail|error|couldn't|cannot|offline|timed out)\b", result, re.I) else "reported_complete"
        for item in reversed(self._state["open_loops"]):
            if item.get("status") == "pending":
                item.update(status=outcome, result=result[:1000], updated_at=time.time()); break

    def pin(self, text):
        with self.lock:
            item = {"id": uuid.uuid4().hex[:10], "text": self._redact(text).strip(), "at": time.time()}
            if not item["text"]: raise ValueError("Memory text is empty")
            self._state["pins"].append(item); self._state["pins"] = self._state["pins"][-200:]
            self._save(); self.observe("system", f"Pinned memory: {item['text']}", kind="memory")
            return item

    def forget(self, event_id):
        with self.lock:
            events = self._read_events(None); found = False
            for item in events:
                if item.get("id") == event_id:
                    item["text"] = "[FORGOTTEN BY USER]"; item["metadata"] = {}; found = True
            if found:
                tmp = self.events_path.with_suffix(".tmp")
                tmp.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in events), encoding="utf-8")
                os.replace(tmp, self.events_path)
            before = len(self._state["pins"])
            self._state["pins"] = [x for x in self._state["pins"] if x.get("id") != event_id]
            found = found or len(self._state["pins"]) != before
            self._save(); return found

    def search(self, query, limit=30):
        terms = [x for x in re.findall(r"\w+", query.lower()) if len(x) > 1]
        events = self._read_events(10000)
        if not terms: return events[-limit:][::-1]
        scored = [(sum(term in item.get("text", "").lower() for term in terms), item) for item in events]
        return [item for score, item in sorted(scored, key=lambda x: (x[0], x[1].get("at", 0)), reverse=True)
                if score > 0][:limit]

    def recap(self):
        events = [x for x in self._read_events(200) if x.get("kind") != "session"]
        previous = [x for x in events if x.get("session_id") != self.session_id][-12:]
        unfinished = [x for x in self._state["open_loops"] if x.get("status") in {"pending", "failed"}][-10:]
        return {"last_session": previous, "unfinished": unfinished,
                "message": ("I remember the previous session." if previous else "This is the first recorded session.")}

    def answer_query(self, text: str, workspace=None):
        """Answer continuity/awareness questions without pretending to read minds."""
        value = (text or "").lower().strip()
        if re.search(r"\b(read my mind|mind read|dimag (?:read|padh)|mera dimag)\b", value):
            prefs = self._state["profile"].get("preferences", {})
            return ("Main tumhara mind literally read nahi kar sakta. Main tumhare words, repeated choices, "
                    f"aur approved actions se working model banata hoon. Abhi language={prefs.get('language', 'learning')}, "
                    f"style={prefs.get('response_style', 'learning')}; har inference Memory UI me auditable hai.")
        if re.search(r"\b(last time|last session|pichli baar|pichle session|kya kya kiya|where were we|yaad hai)\b", value):
            recap = self.recap(); lines = [x.get("text", "") for x in recap["last_session"][-6:]]
            pending = recap["unfinished"]
            return ("Last session context:\n- " + "\n- ".join(lines) if lines else recap["message"]) + \
                   (f"\nUnresolved threads: {len(pending)}." if pending else "\nNo unresolved thread is recorded.")
        if re.search(r"\b(what are you thinking|kya soch|what did you notice|imagine|self aware|reflection)\b", value):
            reflection = self.reflect(workspace)
            return "Current reflections:\n" + "\n".join(
                f"- {idea['thought']} (basis: {idea['basis']})" for idea in reflection["ideas"])
        if re.search(r"\b(temperature|temp |wifi|wi-fi|ssid|connected devices?|device connected|cpu usage|ram usage|memory usage|system awareness|pc status)\b", value):
            snap = self.system_snapshot(force=True); perf = snap.get("performance", {}); net = snap.get("network", {})
            temps = snap.get("temperatures", [])
            temp_text = ", ".join(f"{x['label']} {x['celsius']}°C" for x in temps) or snap.get("temperature_note", "Unavailable")
            return (f"PC awareness: CPU {perf.get('cpu_percent', 'unknown')}%, RAM {perf.get('memory_percent', 'unknown')}%, "
                    f"disk {perf.get('disk_percent', 'unknown')}% used. Wi-Fi "
                    f"{'connected to ' + (net.get('ssid') or 'an unnamed network') if net.get('wifi_connected') else 'is not connected'}; "
                    f"{snap.get('devices', {}).get('count', 0)} present devices detected. Temperature: {temp_text}")
        return None

    def reflect(self, workspace=None):
        with self.lock:
            profile = self._state["profile"]; telemetry = self.system_snapshot()
            ideas = []
            top = list(profile.get("topics", {}))[:4]
            if top:
                ideas.append({"thought": f"Your recurring focus is {', '.join(top)}. I should preserve related context across sessions.",
                              "confidence": .78, "basis": "conversation frequency"})
            pending = [x for x in self._state["open_loops"] if x.get("status") in {"pending", "failed"}]
            if pending:
                ideas.append({"thought": f"There are {len(pending)} unresolved or failed threads worth revisiting.",
                              "confidence": .95, "basis": "action journal"})
            cpu = telemetry.get("performance", {}).get("cpu_percent", 0)
            memory = telemetry.get("performance", {}).get("memory_percent", 0)
            if cpu > 85 or memory > 88:
                ideas.append({"thought": "The PC is under pressure; pausing heavy background work may improve responsiveness.",
                              "confidence": .9, "basis": "live telemetry"})
            if workspace and workspace.get("duplicate_waste_bytes", 0) > 100 * 1024 * 1024:
                mb = workspace["duplicate_waste_bytes"] / 1048576
                ideas.append({"thought": f"Workspace duplicates use about {mb:.0f} MB. I can prepare a reversible cleanup plan.",
                              "confidence": .92, "basis": "workspace index"})
            if not ideas:
                ideas.append({"thought": "No urgent pattern stands out. I will keep observing without interrupting.",
                              "confidence": .7, "basis": "current context"})
            reflection = {"id": uuid.uuid4().hex[:10], "at": time.time(), "ideas": ideas[:6]}
            self._state["reflections"].append(reflection); self._state["reflections"] = self._state["reflections"][-100:]
            self._save(); return reflection

    def system_snapshot(self, force=False):
        if not force and time.time() - self._telemetry_cache[1] < 15:
            return self._telemetry_cache[0]
        snapshot = {"captured_at": time.time(), "performance": {}, "network": {},
                    "devices": {"present": [], "count": 0, "classes": {}}, "temperatures": []}
        if psutil:
            try:
                vm = psutil.virtual_memory(); root = Path.home().anchor or str(self.root.anchor)
                disk = psutil.disk_usage(root)
                snapshot["performance"] = {"cpu_percent": psutil.cpu_percent(interval=.15),
                    "cpu_count": psutil.cpu_count(), "memory_percent": vm.percent,
                    "memory_used_gb": round(vm.used / 1073741824, 1), "memory_total_gb": round(vm.total / 1073741824, 1),
                    "disk_percent": disk.percent, "disk_free_gb": round(disk.free / 1073741824, 1),
                    "boot_time": psutil.boot_time()}
                battery = psutil.sensors_battery()
                if battery: snapshot["performance"]["battery"] = {"percent": battery.percent, "plugged": battery.power_plugged}
                stats = psutil.net_if_stats()
                snapshot["network"]["adapters"] = [{"name": name, "up": value.isup, "speed_mbps": value.speed}
                    for name, value in stats.items() if not name.lower().startswith("loopback")]
                if hasattr(psutil, "sensors_temperatures"):
                    for group, readings in (psutil.sensors_temperatures() or {}).items():
                        for reading in readings:
                            snapshot["temperatures"].append({"source": group, "label": reading.label or group,
                                                              "celsius": reading.current})
            except Exception:
                pass
        if os.name == "nt":
            snapshot["network"].update(self._windows_network())
            snapshot["devices"] = self._windows_devices()
            if not snapshot["temperatures"]:
                snapshot["temperatures"] = self._windows_temperatures()
        snapshot["temperature_note"] = ("Only readings exposed by installed hardware drivers are shown."
            if snapshot["temperatures"] else "No reliable temperature sensor is exposed to Windows; no value was guessed.")
        self._telemetry_cache = (snapshot, time.time()); return snapshot

    @staticmethod
    def _run(command, timeout=7):
        try:
            return subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                                  encoding="utf-8", errors="replace").stdout.strip()
        except Exception:
            return ""

    def _windows_network(self):
        raw = self._run(["netsh", "wlan", "show", "interfaces"])
        def value(label):
            match = re.search(rf"^\s*{label}\s*:\s*(.+)$", raw, re.I | re.M)
            return match.group(1).strip() if match else ""
        state = value("State"); ssid = value("SSID")
        return {"wifi_on": bool(raw) and "no wireless interface" not in raw.lower(),
                "wifi_connected": state.lower() == "connected", "ssid": ssid,
                "signal": value("Signal"), "radio": value("Radio type")}

    def _windows_devices(self):
        script = ("$d=@(Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | "
                  "Where-Object {$_.Status -eq 'OK'}); "
                  "@{Count=$d.Count;Items=@($d | Select-Object -First 100 Class,FriendlyName,Status)} | "
                  "ConvertTo-Json -Depth 4 -Compress")
        raw = self._run(["powershell", "-NoProfile", "-Command", script], 10)
        try:
            payload = json.loads(raw) if raw else {}
            items = payload.get("Items", []) if isinstance(payload, dict) else payload
            if isinstance(items, dict): items = [items]
            clean = [{"class": x.get("Class") or "Other", "name": x.get("FriendlyName") or "Unknown",
                      "status": x.get("Status") or ""} for x in items]
            classes = Counter(x["class"] for x in clean)
            return {"present": clean, "count": int(payload.get("Count", len(clean))) if isinstance(payload, dict) else len(clean),
                    "classes": dict(classes), "listed": len(clean)}
        except Exception:
            return {"present": [], "count": 0, "classes": {}}

    def _windows_temperatures(self):
        readings = []
        raw = self._run(["nvidia-smi", "--query-gpu=name,temperature.gpu", "--format=csv,noheader,nounits"], 3)
        for line in raw.splitlines():
            try:
                name, temp = [x.strip() for x in line.rsplit(",", 1)]
                readings.append({"source": "nvidia", "label": name, "celsius": float(temp)})
            except Exception:
                pass
        return readings

    def state(self, include_telemetry=True):
        with self.lock:
            return {"profile": self._state["profile"], "pins": self._state["pins"][-30:],
                    "open_loops": self._state["open_loops"][-30:],
                    "reflections": self._state["reflections"][-10:],
                    "sessions": self._state["sessions"][-10:], "settings": self._state["settings"],
                    "recent": self._read_events(40)[::-1], "recap": self.recap(),
                    "telemetry": self.system_snapshot() if include_telemetry else {}}

    def configure(self, **changes):
        with self.lock:
            for key in ("remember_context", "proactive_reflection"):
                if key in changes: self._state["settings"][key] = bool(changes[key])
            self._save(); return self._state["settings"]

    def voice_output(self):
        with self.lock:
            output = self._state["settings"].get("voice_output")
            return output if output in VOICE_OUTPUTS else DEFAULT_VOICE_OUTPUT

    def set_voice_output(self, output: str):
        if output not in VOICE_OUTPUTS:
            raise ValueError("Choose Gemini Live, Windows SAPI, or Fish Audio.")
        if output == "sapi" and os.name != "nt":
            raise ValueError("Windows SAPI is available on Windows.")
        with self.lock:
            previous = self.voice_output()
            self._state["settings"]["voice_output"] = output
            try:
                self._save()
            except OSError:
                self._state["settings"]["voice_output"] = previous
                raise
        return output
