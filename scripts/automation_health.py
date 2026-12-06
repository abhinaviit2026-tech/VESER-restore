"""Report only real automation readiness; never claim an unconfigured service works."""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import socket
import sys
from pathlib import Path
from dataclasses import dataclass


@dataclass(frozen=True)
class Check:
    name: str
    ready: bool
    detail: str


def _module(name: str, label: str) -> Check:
    ok = importlib.util.find_spec(name) is not None
    workers = {"browser_use": "browser-use", "gpt_researcher": "gpt-researcher"}
    if not ok and name in workers:
        folder = Path(__file__).resolve().parents[1] / ".automation" / (workers[name] + "-env")
        if (folder / "Lib" / "site-packages" / name / "__init__.py").is_file():
            return Check(label, True, "installed in isolated worker")
    return Check(label, ok, "installed" if ok else f"missing Python package: {name}")


def _command(name: str, label: str) -> Check:
    path = shutil.which(name)
    return Check(label, bool(path), path or f"command not found: {name}")


def _port(port: int, label: str) -> Check:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.35):
            return Check(label, True, f"listening on localhost:{port}")
    except OSError:
        return Check(label, False, f"not listening on localhost:{port}")


def checks() -> list[Check]:
    keys = {
        "Gemini planner": bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")),
        "Langfuse tracing": bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")),
        "LiteLLM gateway": bool(os.environ.get("LITELLM_PROXY_API_BASE")),
    }
    return [
        _module("langgraph", "LangGraph orchestration"),
        _module("pywinauto", "Windows UI automation"),
        _module("qdrant_client", "Qdrant client"),
        _module("litellm", "LiteLLM client"),
        _module("langfuse", "Langfuse SDK"),
        _module("temporalio", "Temporal client"),
        _module("browser_use", "Browser-use agent"),
        _module("gpt_researcher", "GPT Researcher"),
        _command("docker", "Docker Desktop"),
        _command("temporal", "Temporal CLI"),
        _port(8080, "Port 8080 (AI Gateway or Activepieces)"),
        _port(8000, "OpenHands source launcher port"),
        _port(7233, "Temporal service"),
        *[Check(name, ready, "configured" if ready else "credentials/config missing") for name, ready in keys.items()],
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    report = checks()
    if args.compact:
        for item in report:
            print(f"{'[OK]' if item.ready else '[--]'} {item.name}: {item.detail}")
    else:
        print("VESPER automation readiness")
        print("=" * 28)
        for item in report:
            print(f"{'[OK]' if item.ready else '[--]'} {item.name:24s} {item.detail}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
