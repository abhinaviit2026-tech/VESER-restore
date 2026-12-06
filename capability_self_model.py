"""Grounded self-model built from Vesper's real source tree and tool catalogs."""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path


class CapabilitySelfModel:
    IGNORE = {".git", "node_modules", "dist", "build", "runtime", "data", "venv",
              "jarvis_env", "tools", "__pycache__", ".pytest_cache"}

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.path = self.root / "data" / "continuity_core" / "capability_snapshot.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self._current = None

    def _source_files(self):
        roots = [self.root / "vesper.py", self.root / "vesper_bridge.py",
                 self.root / "continuity_core.py", self.root / "workspace_brain.py",
                 self.root / "flagship_services.py", self.root / "adaptive_ui_control.py",
                 self.root / "desktop_launcher.py", self.root / "download_manager.py",
                 self.root / "vesper_live.py"]
        roots += list((self.root / "vesper_os").rglob("*.py"))
        roots += list((self.root / "cursor" / "src").rglob("*.jsx"))
        roots += list((self.root / "cursor" / "src").rglob("*.js"))
        seen = set()
        for path in roots:
            if not path.is_file() or path in seen or any(part in self.IGNORE for part in path.parts):
                continue
            seen.add(path); yield path

    @staticmethod
    def _hash(path):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(131072), b""):
                digest.update(chunk)
        return digest.hexdigest()[:16]

    def _python_symbols(self, path):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            return [], [], ""
        classes, functions = [], []
        for node in tree.body:
            if isinstance(node, ast.ClassDef): classes.append(node.name)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
                functions.append(node.name)
        return classes, functions, (ast.get_docstring(tree) or "").split("\n", 1)[0][:240]

    def _legacy_tools(self):
        path = self.root / "vesper.py"
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
            for node in tree.body:
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "vesper_TOOLS" for t in node.targets):
                    value = ast.literal_eval(node.value)
                    return [{"name": item.get("name", ""), "description": item.get("description", ""),
                             "source": "vesper.py"}
                            for item in value[0].get("function_declarations", []) if item.get("name")]
        except Exception:
            pass
        return []

    def _protocols(self):
        try:
            text = (self.root / "vesper_bridge.py").read_text(encoding="utf-8", errors="replace")
            return sorted(set(re.findall(r'(?:if|elif)\s+mtype\s*==\s*["\']([^"\']+)', text)))
        except Exception:
            return []

    def _connector_tools(self):
        found = []
        for path in (self.root / "vesper_os" / "connectors").glob("*/connector.py"):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Call):
                        continue
                    call_name = getattr(node.func, "id", "") or getattr(node.func, "attr", "")
                    if call_name != "ToolSpec":
                        continue
                    values = {kw.arg: kw.value for kw in node.keywords if kw.arg}
                    name_node = values.get("name")
                    description_node = values.get("description")
                    if not isinstance(name_node, ast.Constant) or not isinstance(name_node.value, str):
                        continue
                    description = ""
                    try:
                        description = ast.literal_eval(description_node) if description_node else ""
                    except Exception:
                        description = ""
                    found.append({"name": name_node.value, "description": description,
                                  "source": str(path.relative_to(self.root)).replace("\\", "/")})
            except Exception:
                pass
        return found

    def _live_tools(self):
        path = self.root / "vesper_bridge.py"
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if node.name != "_live_tool_declarations":
                    continue
                returned = next((item.value for item in node.body if isinstance(item, ast.Return)), None)
                value = ast.literal_eval(returned)
                return [{"name": item.get("name", ""), "description": item.get("description", ""),
                         "source": "vesper_bridge.py:live"}
                        for item in value if item.get("name")]
        except Exception:
            pass
        return []

    def build(self, runtime_tools=None):
        files, modules, components = {}, [], []
        for path in self._source_files():
            rel = str(path.relative_to(self.root)).replace("\\", "/")
            stat = path.stat(); entry = {"path": rel, "size": stat.st_size,
                "modified": stat.st_mtime, "sha": self._hash(path)}
            if path.suffix == ".py":
                classes, functions, doc = self._python_symbols(path)
                entry.update(classes=classes, functions=functions, summary=doc)
                if classes or functions:
                    modules.append({"path": rel, "classes": classes, "functions": functions, "summary": doc})
            elif path.suffix == ".jsx":
                text = path.read_text(encoding="utf-8", errors="replace")
                names = re.findall(r"export\s+default\s+function\s+(\w+)|function\s+(\w+)\s*\(", text)
                found = [a or b for a, b in names]
                components.extend({"name": name, "path": rel} for name in found[:10])
            files[rel] = entry
        tools = self._legacy_tools() + self._connector_tools() + self._live_tools()
        known = {x["name"] for x in tools}
        for name in runtime_tools or []:
            if name not in known: tools.append({"name": name, "description": "Registered VesperOS tool", "source": "registry"})
        connectors = sorted(p.parent.name for p in (self.root / "vesper_os" / "connectors").glob("*/manifest.py"))
        return {"captured_at": time.time(), "tools": sorted(tools, key=lambda x: x["name"]),
                "protocols": self._protocols(), "connectors": connectors,
                "modules": modules, "components": components, "files": files}

    def scan(self, runtime_tools=None):
        with self.lock:
            current = self.build(runtime_tools)
            try: previous = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception: previous = None
            def names(value, key): return {x["name"] if isinstance(x, dict) else x for x in value.get(key, [])}
            if previous:
                added_tools = sorted(names(current, "tools") - names(previous, "tools"))
                removed_tools = sorted(names(previous, "tools") - names(current, "tools"))
                added_protocols = sorted(set(current["protocols"]) - set(previous.get("protocols", [])))
                added_components = sorted(names(current, "components") - names(previous, "components"))
                old_files = previous.get("files", {})
                new_files = sorted(set(current["files"]) - set(old_files))
                changed_files = sorted(path for path in current["files"] if path in old_files
                                       and current["files"][path]["sha"] != old_files[path].get("sha"))
            else:
                added_tools = []; removed_tools = []; added_protocols = []; added_components = []
                new_files = []; changed_files = []
            diff = {"first_scan": previous is None, "added_tools": added_tools,
                    "removed_tools": removed_tools, "added_protocols": added_protocols,
                    "added_components": added_components, "new_files": new_files,
                    "changed_files": changed_files, "detected_at": time.time(), "acknowledged": False}
            if previous is not None and not any(diff[k] for k in ("added_tools", "removed_tools", "added_protocols", "added_components", "new_files", "changed_files")):
                diff["acknowledged"] = True
            current["last_diff"] = diff
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path); self._current = current
            return self.state()

    def state(self):
        with self.lock:
            if self._current is None:
                try: self._current = json.loads(self.path.read_text(encoding="utf-8"))
                except Exception: return self.scan()
            value = dict(self._current)
            value["counts"] = {"tools": len(value.get("tools", [])), "protocols": len(value.get("protocols", [])),
                "connectors": len(value.get("connectors", [])), "modules": len(value.get("modules", [])),
                "components": len(value.get("components", [])), "files": len(value.get("files", {}))}
            value["announcement"] = self.announcement(value.get("last_diff", {}))
            return value

    @staticmethod
    def announcement(diff):
        if not diff or diff.get("acknowledged"): return ""
        if diff.get("first_scan"):
            return "Mera naya Capability Self-Model online hai—ab mujhe apne tools, modules, UI aur files ka grounded catalog pata hai."
        bits = []
        if diff.get("added_tools"): bits.append("new tools: " + ", ".join(diff["added_tools"][:8]))
        if diff.get("added_protocols"): bits.append("new system features: " + ", ".join(diff["added_protocols"][:8]))
        if diff.get("added_components"): bits.append("new UI: " + ", ".join(diff["added_components"][:6]))
        if diff.get("new_files"): bits.append(f"{len(diff['new_files'])} new source files")
        if not bits and diff.get("changed_files"): bits.append(f"{len(diff['changed_files'])} internal files updated")
        return "Maine apne andar update detect kiya—" + "; ".join(bits) + "."

    def acknowledge(self):
        with self.lock:
            if self._current and self._current.get("last_diff"):
                self._current["last_diff"]["acknowledged"] = True
                self.path.write_text(json.dumps(self._current, indent=2, ensure_ascii=False), encoding="utf-8")

    def inspect_file(self, relative_path: str, query=""):
        raw = (relative_path or "").strip().strip('"\'')
        path = (self.root / raw).resolve()
        try: path.relative_to(self.root)
        except ValueError: raise PermissionError("Self inspection is limited to Vesper's workspace")
        if not path.exists(): return {"exists": False, "path": raw}
        result = {"exists": True, "path": str(path.relative_to(self.root)).replace("\\", "/"),
                  "size": path.stat().st_size, "modified": path.stat().st_mtime, "is_file": path.is_file()}
        if not path.is_file():
            result["children"] = [x.name for x in list(path.iterdir())[:100]]; return result
        if path.stat().st_size > 1_000_000:
            result["summary"] = "File exists but is too large for inline self-inspection."; return result
        text = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix == ".py":
            classes, functions, doc = self._python_symbols(path)
            result.update(classes=classes, functions=functions, summary=doc)
        lines = text.splitlines(); terms = [x.lower() for x in re.findall(r"\w+", query) if len(x) > 2]
        index = next((i for i, line in enumerate(lines) if terms and all(t in line.lower() for t in terms)), 0)
        result["snippet"] = "\n".join(lines[max(0, index - 3):index + 12])[:5000]
        return result

    def answer_query(self, text):
        value = (text or "").lower()
        if re.search(r"\b(what can you do|kya kya (?:kar|krr)|your features|apne features|capabilities|khud ke bare)\b", value):
            state = self.state(); c = state["counts"]
            groups = [x["name"] for x in state.get("tools", [])[:18]]
            return (f"Mujhe apna grounded capability map pata hai: {c['tools']} executable tools, "
                    f"{c['connectors']} connectors, {c['protocols']} UI/bridge operations aur {c['modules']} code modules. "
                    f"Examples: {', '.join(groups)}. Full live catalog Memory UI ke Self Model panel me hai.")
        if re.search(r"\b(new feature|naya feature|update (?:me|mein)|kya naya|what changed)\b", value):
            return self.state().get("announcement") or "Latest scan me koi unannounced capability change nahi mila."
        match = re.search(r"(?:inspect|read|check|feel|dekho|padho|padh)\s+(?:your |apni )?(?:file )?([\w./\\-]+\.(?:py|jsx|js|json|md|txt|css))", text, re.I)
        if match:
            info = self.inspect_file(match.group(1))
            if not info.get("exists"): return f"Grounded check: {match.group(1)} exist nahi karti."
            symbols = (info.get("classes", []) + info.get("functions", []))[:15]
            return (f"Haan, {info['path']} exists ({info['size']} bytes). "
                    f"Purpose: {info.get('summary') or 'no module description'}. "
                    f"Isme ye symbols hain: {', '.join(symbols) or 'none detected'}." )
        return None
