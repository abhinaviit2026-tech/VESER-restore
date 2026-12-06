"""Self-healing development environment diagnostics."""

from __future__ import annotations

import importlib.util
import os
import shutil
import socket
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class DiagnosticFinding:
    name: str
    status: str
    detail: str
    fix: str = ""
    risk: str = "low"


@dataclass
class DiagnosticReport:
    root: str
    findings: list[DiagnosticFinding] = field(default_factory=list)

    def format(self) -> str:
        lines = [f"Dev Environment Doctor: {self.root}"]
        for f in self.findings:
            line = f"- {f.name}: {f.status} - {f.detail}"
            if f.fix and f.status != "ok":
                line += f" | Fix: {f.fix}"
            lines.append(line)
        return "\n".join(lines)


class DevEnvironmentDoctor:
    def diagnose(self, root: str | Path) -> DiagnosticReport:
        root_path = Path(root).expanduser().resolve()
        report = DiagnosticReport(root=str(root_path))
        self._check_python(root_path, report)
        self._check_node(root_path, report)
        self._check_ports(report)
        self._check_api_keys(root_path, report)
        self._check_common_packages(report)
        return report

    def _check_python(self, root: Path, report: DiagnosticReport) -> None:
        py = shutil.which("python") or shutil.which("py")
        report.findings.append(DiagnosticFinding("Python", "ok" if py else "missing", py or "python not on PATH", "Install Python or add it to PATH."))
        pip = shutil.which("pip")
        report.findings.append(DiagnosticFinding("pip", "ok" if pip else "missing", pip or "pip not on PATH", "Run python -m ensurepip or repair Python install."))
        has_venv = any((root / name).exists() for name in ("venv", ".venv", "jarvis_env"))
        report.findings.append(DiagnosticFinding("Virtual environment", "ok" if has_venv else "warning", "venv/.venv/jarvis_env detected" if has_venv else "no local virtual environment detected", "Create one with python -m venv .venv."))
        if (root / "requirements.txt").exists():
            report.findings.append(DiagnosticFinding("requirements.txt", "ok", "Python dependency file present.", "pip install -r requirements.txt", "medium"))

    def _check_node(self, root: Path, report: DiagnosticReport) -> None:
        if not (root / "package.json").exists():
            return
        npm = shutil.which("npm")
        report.findings.append(DiagnosticFinding("npm", "ok" if npm else "missing", npm or "npm not on PATH", "Install Node.js LTS."))
        if not (root / "node_modules").exists():
            report.findings.append(DiagnosticFinding("node_modules", "warning", "Dependencies are not installed.", "npm install", "medium"))

    def _check_ports(self, report: DiagnosticReport) -> None:
        for port in (3000, 5000, 5173, 8000, 8765):
            if self._port_open(port):
                report.findings.append(DiagnosticFinding(f"Port {port}", "busy", "A process is listening on this port.", "Use a different port or stop the owning process.", "high"))

    def _check_api_keys(self, root: Path, report: DiagnosticReport) -> None:
        providers = {
            "GEMINI_API_KEY": "Gemini",
            "OPENAI_API_KEY": "OpenAI",
            "ANTHROPIC_API_KEY": "Anthropic",
            "GITHUB_TOKEN": "GitHub",
        }
        env_text = ""
        env_path = root / ".env"
        if env_path.exists():
            try:
                env_text = env_path.read_text(encoding="utf-8", errors="replace")
            except Exception:
                env_text = ""
        for key, provider in providers.items():
            exists = bool(os.environ.get(key)) or f"{key}=" in env_text
            report.findings.append(DiagnosticFinding(f"{provider} key", "ok" if exists else "missing", "key exists; value hidden" if exists else "not found in environment or local .env", f"Add {key}=... to .env if this provider is required."))

    def _check_common_packages(self, report: DiagnosticReport) -> None:
        package_names = {
            "google.generativeai": "google-generativeai",
            "chromadb": "chromadb",
            "sounddevice": "sounddevice",
            "speech_recognition": "SpeechRecognition",
            "selenium": "selenium",
            "playwright": "playwright",
        }
        for mod, package in package_names.items():
            ok = importlib.util.find_spec(mod) is not None
            report.findings.append(DiagnosticFinding(f"Python package {mod}", "ok" if ok else "missing", "installed" if ok else "not importable", f"pip install {package}", "medium"))

    @staticmethod
    def _port_open(port: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            return sock.connect_ex(("127.0.0.1", port)) == 0
