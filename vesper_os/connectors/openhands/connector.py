"""OpenHands (formerly OpenDevin) — isolated coding worker.

This connector delegates coding tasks to an OpenHands instance running as a
separate service.  OpenHands is NOT merged into VESPER's core — it runs in its
own container/process and is called via its REST API.

Default endpoint: ``http://localhost:3000`` (configurable via OPENHANDS_URL env).

Three tools:
* **openhands.code_task** — solve a coding task (write new code, refactor, etc.)
* **openhands.fix_bug** — describe a bug and get a fix
* **openhands.review_code** — get code review suggestions
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec

log = logging.getLogger("vesper_os.connectors.openhands")

_DEFAULT_URL = "http://localhost:3000"


class OpenHandsConnector(Connector):
    name = "openhands"

    def on_load(self) -> None:
        self._base_url = os.environ.get("OPENHANDS_URL", _DEFAULT_URL).rstrip("/")

    def health_check(self):
        try:
            import requests  # type: ignore[import-untyped]
            resp = requests.get(f"{self._base_url}/health", timeout=5)
            if resp.ok:
                return True, f"OpenHands reachable at {self._base_url}"
            return False, f"OpenHands returned HTTP {resp.status_code}"
        except Exception as e:  # noqa: BLE001
            return False, f"OpenHands not reachable at {self._base_url}: {e}"

    def tools(self):
        return self.bind_tools([
            ToolSpec(
                name="openhands.code_task",
                description="Give a coding task description and get a solution. "
                            "Uses OpenHands AI coding agent to write, refactor, or implement code.",
                params=[
                    ToolParam("task", "string",
                              "Description of the coding task", required=True),
                    ToolParam("language", "string",
                              "Programming language (optional — auto-detected)"),
                    ToolParam("workspace", "string",
                              "Path to workspace/project directory (optional)"),
                ],
                returns="value=code solution text; data.files=list of modified files",
                examples=[
                    "write a Python script to scrape Amazon prices",
                    "ek REST API banao Flask mein for todo app",
                    "create a React component for a login form",
                    "refactor this function to use async/await",
                    "Python mein web scraper likh do",
                ],
                handler=self._code_task,
            ),
            ToolSpec(
                name="openhands.fix_bug",
                description="Describe a bug and get a fix suggestion from OpenHands.",
                params=[
                    ToolParam("description", "string",
                              "Description of the bug", required=True),
                    ToolParam("file_path", "string",
                              "Path to the file with the bug (optional)"),
                    ToolParam("error_message", "string",
                              "The error message if any (optional)"),
                ],
                returns="value=fix description and code",
                examples=[
                    "my Flask app crashes on /login route with KeyError",
                    "ye code mein TypeError aa raha hai, fix karo",
                    "fix the memory leak in the data processing pipeline",
                ],
                handler=self._fix_bug,
            ),
            ToolSpec(
                name="openhands.review_code",
                description="Review code and suggest improvements.",
                params=[
                    ToolParam("code", "string",
                              "Code to review (or file path)", required=True),
                    ToolParam("focus", "string",
                              "What to focus on: security, performance, readability, all",
                              enum=["security", "performance", "readability", "all"],
                              default="all"),
                ],
                returns="value=review comments and suggestions",
                side_effects=False,
                examples=[
                    "review this Python function for security issues",
                    "is code ko check karo performance ke liye",
                    "review my API endpoint code",
                ],
                handler=self._review_code,
            ),
        ])

    def _code_task(self, task: str, language: str = "",
                   workspace: str = "") -> ToolResult:
        payload = {"task": task}
        if language:
            payload["language"] = language
        if workspace:
            payload["workspace"] = workspace
        return self._call_api("/api/task", payload, "code_task")

    def _fix_bug(self, description: str, file_path: str = "",
                 error_message: str = "") -> ToolResult:
        task = f"Fix this bug: {description}"
        if file_path:
            task += f"\nFile: {file_path}"
        if error_message:
            task += f"\nError: {error_message}"
        return self._call_api("/api/task", {"task": task}, "fix_bug")

    def _review_code(self, code: str, focus: str = "all") -> ToolResult:
        task = f"Review this code (focus: {focus}):\n\n{code}"
        return self._call_api("/api/task", {"task": task}, "review_code")

    def _call_api(self, endpoint: str, payload: dict,
                  tool_name: str) -> ToolResult:
        try:
            import requests  # type: ignore[import-untyped]
        except ImportError:
            return ToolResult.fail("requests library not installed")

        url = f"{self._base_url}{endpoint}"
        try:
            resp = requests.post(url, json=payload, timeout=300)
            if resp.ok:
                data = resp.json()
                result_text = data.get("result", data.get("output", str(data)))
                files = data.get("files", [])
                return ToolResult.success(
                    value=result_text,
                    summary=str(result_text)[:200],
                    files=files,
                )
            return ToolResult.fail(
                f"OpenHands API error ({resp.status_code}): {resp.text[:200]}"
            )
        except requests.exceptions.ConnectionError:
            return ToolResult.fail(
                f"OpenHands not reachable at {self._base_url}. "
                f"Start it with: docker run -p 3000:3000 ghcr.io/all-hands-ai/openhands"
            )
        except requests.exceptions.Timeout:
            return ToolResult.fail(
                f"OpenHands {tool_name} timed out (>5 min). The task may be too complex."
            )
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"OpenHands {tool_name} failed: {e}")
