"""Filesystem scanners used by Project Mode."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

IGNORED_DIRS = {
    ".git",
    ".pytest_cache",
    "__pycache__",
    "node_modules",
    "venv",
    ".venv",
    "jarvis_env",
    "dist",
    "build",
    ".next",
    "runtime",
}

TEXT_EXTS = {
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".json",
    ".md",
    ".txt",
    ".toml",
    ".yaml",
    ".yml",
    ".env",
    ".ini",
    ".cfg",
}


@dataclass
class ProjectScan:
    root: str
    project_type: list[str] = field(default_factory=list)
    tech_stack: list[str] = field(default_factory=list)
    package_managers: list[str] = field(default_factory=list)
    entry_points: list[str] = field(default_factory=list)
    readmes: list[str] = field(default_factory=list)
    docs: list[str] = field(default_factory=list)
    env_files: list[dict] = field(default_factory=list)
    git_status: str = ""
    todos: list[dict] = field(default_factory=list)
    recent_logs: list[str] = field(default_factory=list)
    running_ports: list[dict] = field(default_factory=list)
    test_commands: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    likely_modules: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    important_files: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return self.__dict__.copy()


class ProjectScanner:
    def __init__(self, max_files: int = 600, max_todos: int = 80):
        self.max_files = max_files
        self.max_todos = max_todos

    def scan(self, root: str | Path) -> ProjectScan:
        root_path = Path(root).expanduser().resolve()
        scan = ProjectScan(root=str(root_path))
        if not root_path.exists():
            scan.problems.append(f"Project path does not exist: {root_path}")
            return scan
        files = self._collect_files(root_path)
        names = {p.name.lower() for p in files}
        rels = [self._rel(root_path, p) for p in files]

        self._detect_stack(root_path, files, names, scan)
        scan.readmes = [r for r in rels if Path(r).name.lower().startswith("readme")]
        scan.docs = [r for r in rels if r.lower().startswith(("docs/", "doc/"))][:20]
        scan.env_files = self._scan_env_files(root_path, files)
        scan.git_status = self._git_status(root_path)
        scan.todos = self._scan_todos(root_path, files)
        scan.recent_logs = self._recent_logs(root_path, files)
        scan.running_ports = self._running_ports()
        scan.likely_modules = self._likely_modules(root_path)
        scan.important_files = self._important_files(files, root_path)
        self._infer_problems(scan)
        return scan

    def _collect_files(self, root: Path) -> list[Path]:
        out: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS and not d.startswith(".cache")]
            for name in filenames:
                p = Path(dirpath) / name
                out.append(p)
                if len(out) >= self.max_files:
                    return out
        return out

    def _detect_stack(self, root: Path, files: list[Path], names: set[str], scan: ProjectScan) -> None:
        suffixes = {p.suffix.lower() for p in files}
        if "package.json" in names:
            scan.project_type.append("Node")
            scan.tech_stack.append("JavaScript/TypeScript")
            pkg = self._read_json(root / "package.json")
            deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
            scripts = pkg.get("scripts") or {}
            if "vite" in deps:
                scan.project_type.append("Vite")
            if "react" in deps:
                scan.project_type.append("React")
            if "electron" in deps:
                scan.project_type.append("Electron")
            if "@tauri-apps/api" in deps or "src-tauri" in names:
                scan.project_type.append("Tauri")
            for key in ("dev", "start", "serve", "electron", "tauri"):
                if key in scripts:
                    scan.commands.append(f"npm run {key}")
            if "test" in scripts:
                scan.test_commands.append("npm test")
            scan.entry_points += [x for x in ["src/main.jsx", "src/main.tsx", "src/App.jsx", "server.js", "index.js"] if (root / x).exists()]
        if "requirements.txt" in names or "pyproject.toml" in names or ".py" in suffixes:
            scan.project_type.append("Python")
            scan.tech_stack.append("Python")
            scan.commands.append("python vesper.py" if (root / "vesper.py").exists() else "python -m <module>")
            if "pytest.ini" in names or "tests" in [p.name.lower() for p in root.iterdir() if p.is_dir()]:
                scan.test_commands.append("pytest")
            if "requirements.txt" in names:
                scan.package_managers.append("pip")
            if "pyproject.toml" in names:
                scan.package_managers.append("pip/poetry/uv")
            for candidate in ("app.py", "main.py", "vesper.py", "__main__.py"):
                if (root / candidate).exists():
                    scan.entry_points.append(candidate)
        if "package-lock.json" in names:
            scan.package_managers.append("npm")
        if "pnpm-lock.yaml" in names:
            scan.package_managers.append("pnpm")
        if "yarn.lock" in names:
            scan.package_managers.append("yarn")
        py_text = "\n".join(self._safe_read(p, 4000) for p in files if p.suffix == ".py" and p.name in {"app.py", "main.py", "server.py"})
        if "FastAPI(" in py_text:
            scan.project_type.append("FastAPI")
        if "Flask(" in py_text:
            scan.project_type.append("Flask")
        scan.project_type = sorted(set(scan.project_type)) or ["Unknown"]
        scan.tech_stack = sorted(set(scan.tech_stack))
        scan.package_managers = sorted(set(scan.package_managers))
        scan.commands = sorted(set(scan.commands))
        scan.test_commands = sorted(set(scan.test_commands))
        scan.entry_points = sorted(set(scan.entry_points))

    def _scan_env_files(self, root: Path, files: list[Path]) -> list[dict]:
        envs = []
        for p in files:
            if ".env" not in p.name.lower():
                continue
            keys = []
            for line in self._safe_read(p, 6000).splitlines():
                m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
                if m:
                    keys.append(m.group(1))
            envs.append({"path": self._rel(root, p), "keys": keys[:40], "values_hidden": True})
        return envs

    def _scan_todos(self, root: Path, files: list[Path]) -> list[dict]:
        todos = []
        for p in files:
            if p.suffix.lower() not in TEXT_EXTS:
                continue
            for idx, line in enumerate(self._safe_read(p, 120000).splitlines(), 1):
                if re.search(r"\b(TODO|FIXME|HACK|XXX)\b", line, re.I):
                    todos.append({"path": self._rel(root, p), "line": idx, "text": line.strip()[:180]})
                    if len(todos) >= self.max_todos:
                        return todos
        return todos

    def _recent_logs(self, root: Path, files: list[Path]) -> list[str]:
        logs = [p for p in files if p.suffix.lower() in {".log", ".err"}]
        logs.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
        return [self._rel(root, p) for p in logs[:8]]

    def _running_ports(self) -> list[dict]:
        try:
            import psutil
            rows = []
            for c in psutil.net_connections(kind="inet"):
                if c.status != "LISTEN" or not c.laddr:
                    continue
                port = int(c.laddr.port)
                if port in {3000, 4173, 5000, 5173, 8000, 8080, 8765}:
                    rows.append({"port": port, "pid": c.pid})
            return sorted(rows, key=lambda x: x["port"])[:20]
        except Exception:
            return []

    def _likely_modules(self, root: Path) -> list[str]:
        modules = []
        for child in root.iterdir():
            if child.is_dir() and child.name not in IGNORED_DIRS and not child.name.startswith("."):
                if any((child / marker).exists() for marker in ("__init__.py", "package.json")) or child.name in {"src", "app", "core", "server", "client"}:
                    modules.append(child.name)
        return sorted(modules)[:20]

    def _important_files(self, files: list[Path], root: Path) -> list[str]:
        important_names = {"README.md", "package.json", "requirements.txt", "pyproject.toml", "vite.config.js", "vite.config.ts", "app.py", "main.py", "vesper.py"}
        important = [
            self._rel(root, p)
            for p in files
            if p.name in important_names and len(p.relative_to(root).parts) <= 4
        ]
        return sorted(important)[:40]

    def _infer_problems(self, scan: ProjectScan) -> None:
        if not scan.readmes:
            scan.problems.append("No README found.")
        if "Node" in scan.project_type and "npm" not in scan.package_managers and not any(pm in scan.package_managers for pm in ("pnpm", "yarn")):
            scan.problems.append("Node project has package.json but no lockfile detected.")
        if "Python" in scan.project_type and not any(cmd in scan.test_commands for cmd in ("pytest",)):
            scan.problems.append("No Python test command detected.")
        if scan.todos:
            scan.problems.append(f"{len(scan.todos)} TODO/FIXME markers found.")
        if scan.env_files:
            scan.problems.append("Environment files detected; values are hidden and should stay out of source.")

    def _git_status(self, root: Path) -> str:
        try:
            proc = subprocess.run(["git", "status", "-sb"], cwd=root, capture_output=True, text=True, timeout=8)
            return (proc.stdout + proc.stderr).strip()[:4000]
        except Exception:
            return ""

    @staticmethod
    def _read_json(path: Path) -> dict:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    @staticmethod
    def _safe_read(path: Path, limit: int) -> str:
        try:
            return path.read_text(encoding="utf-8", errors="replace")[:limit]
        except Exception:
            return ""

    @staticmethod
    def _rel(root: Path, path: Path) -> str:
        try:
            return path.relative_to(root).as_posix()
        except Exception:
            return str(path)
