"""Terminal connector — run shell commands.

Safety: by default only commands whose executable is in a conservative allowlist
run. Set ``VESPER_TERMINAL_ALLOW_ALL=true`` to lift the allowlist (e.g. on a dev
box you control), or extend it with ``VESPER_TERMINAL_EXTRA_ALLOW=docker,make``.
A hard-coded denylist of obviously destructive patterns is always enforced.
"""

from __future__ import annotations

import re
import shlex
import subprocess

from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec

_DEFAULT_ALLOW = {
    "ls", "dir", "pwd", "cd", "echo", "cat", "type", "whoami", "hostname",
    "git", "python", "python3", "pip", "node", "npm", "npx", "pytest",
    "grep", "find", "where", "head", "tail", "wc", "curl", "ping", "tree",
    "date", "time", "env", "set",
}

_DENY_PATTERNS = [
    r"rm\s+-rf\s+/", r":\(\)\s*\{", r"mkfs", r"dd\s+if=", r"format\s+[a-z]:",
    r">\s*/dev/sd", r"shutdown", r"reboot", r"del\s+/[sqf]", r"rmdir\s+/s",
]


class TerminalConnector(Connector):
    name = "terminal"

    def on_load(self) -> None:
        self.allow_all = self.optional_secret("ALLOW_ALL", "false").lower() in ("1", "true", "yes")
        extra = self.optional_secret("EXTRA_ALLOW", "")
        self.allow = set(_DEFAULT_ALLOW) | {x.strip() for x in extra.split(",") if x.strip()}
        self.deny = [re.compile(p, re.IGNORECASE) for p in _DENY_PATTERNS]

    def tools(self):
        return self.bind_tools([
            ToolSpec(
                name="terminal.run",
                description="Run a shell command and return its stdout/stderr.",
                params=[
                    ToolParam("command", "string", "the command line", required=True),
                    ToolParam("cwd", "string", "working directory"),
                    ToolParam("timeout", "integer", "seconds (default 60)"),
                ],
                returns="value=combined output; data.exit_code, data.stdout, data.stderr",
                examples=["run git status", "execute python --version",
                          "list the running docker containers"],
                handler=self._run,
            ),
        ])

    def _run(self, command: str, cwd: str = "", timeout: int = 60) -> ToolResult:
        for rx in self.deny:
            if rx.search(command):
                return ToolResult.fail(f"refused: command matches a destructive pattern")
        if not self.allow_all:
            try:
                exe = shlex.split(command, posix=False)[0].lower()
            except Exception:  # noqa: BLE001
                exe = command.split()[0].lower()
            exe = exe.rsplit("\\", 1)[-1].rsplit("/", 1)[-1]
            if exe not in self.allow:
                return ToolResult.fail(
                    f"'{exe}' is not allowlisted. Set VESPER_TERMINAL_ALLOW_ALL=true "
                    f"or add it to VESPER_TERMINAL_EXTRA_ALLOW."
                )
        try:
            proc = subprocess.run(
                command, shell=True, capture_output=True, text=True,
                cwd=cwd or None, timeout=int(timeout),
            )
        except subprocess.TimeoutExpired:
            return ToolResult.fail(f"command timed out after {timeout}s")
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"execution failed: {e}")
        out = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
        out = out.strip()
        summary = (out[:200] or f"exit {proc.returncode}")
        return ToolResult(
            ok=(proc.returncode == 0),
            value=out,
            error=None if proc.returncode == 0 else f"exit code {proc.returncode}",
            summary=summary,
            data={"exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr},
        )
