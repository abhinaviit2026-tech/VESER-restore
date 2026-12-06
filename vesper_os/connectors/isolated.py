"""Run a registered worker tool with its own dependency environment."""
import json
import subprocess
import sys
from functools import wraps
from dataclasses import asdict
from pathlib import Path

from vesper_os.core.connector import ToolResult

ROOT = Path(__file__).resolve().parents[2]
WORKERS = {"browser_use": "browser-use", "researcher": "gpt-researcher"}


def isolated_tools(connector, specs):
    python = ROOT / ".automation" / (WORKERS[connector] + "-env") / "Scripts/python.exe"
    if python.is_file() and Path(sys.executable).resolve() != python.resolve():
        def proxy(spec):
            @wraps(spec.handler)
            def call(**kwargs):
                return invoke(connector, spec.name.split(".", 1)[1], kwargs)
            return call
        for spec in specs:
            spec.handler = proxy(spec)
    return specs


def invoke(name, action, args):
    python = ROOT / ".automation" / (WORKERS[name] + "-env") / "Scripts/python.exe"
    if not python.is_file():
        return ToolResult.fail(f"Install the isolated {name} worker first.")
    try:
        job = subprocess.run(
            [str(python), "-X", "utf8", "-m", __name__, name, action],
            cwd=ROOT, input=json.dumps(args), capture_output=True,
            encoding="utf-8", errors="replace", timeout=600,
        )
        marker = "VESPER_RESULT="
        for line in reversed(job.stdout.splitlines()):
            if line.startswith(marker) and job.returncode == 0:
                return ToolResult(**json.loads(line[len(marker):]))
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return ToolResult.fail(f"{name} worker failed: {type(exc).__name__}")
    return ToolResult.fail(f"{name} worker could not complete {action} (exit {job.returncode})")


if __name__ == "__main__":
    name, action = sys.argv[1:]
    if name == "browser_use":
        from .browser_use.connector import BrowserUseConnector as Worker
    elif name == "researcher":
        from .researcher.connector import ResearcherConnector as Worker
    else:
        raise ValueError("Unknown worker")
    worker = Worker()
    if action == "probe":
        ready, detail = worker.health_check()
        result = ToolResult.success(summary=detail) if ready else ToolResult.fail(detail)
    else:
        tool = next(t for t in worker.tools() if t.name == f"{name}.{action}")
        result = tool.handler(**json.load(sys.stdin))
    print("VESPER_RESULT=" + json.dumps(asdict(result), default=str))
