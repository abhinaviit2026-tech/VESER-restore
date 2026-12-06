"""Docker connector — manage local containers.

Uses the ``docker`` Python SDK when available, otherwise shells out to the
``docker`` CLI, so it works on any box with Docker installed regardless of the
SDK. No credentials needed — it talks to the local daemon.
"""

from __future__ import annotations

import json
import subprocess

from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec


class DockerConnector(Connector):
    name = "docker"

    def on_load(self) -> None:
        self.client = None
        try:
            import docker  # type: ignore

            self.client = docker.from_env()
        except Exception:  # noqa: BLE001 — SDK missing or daemon down; use CLI
            self.client = None

    def health_check(self):
        try:
            if self.client:
                self.client.ping()
                return True, "docker SDK connected"
            out = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"],
                                 capture_output=True, text=True, timeout=10)
            if out.returncode == 0:
                return True, f"docker CLI {out.stdout.strip()}"
            return False, "docker daemon not reachable"
        except Exception as e:  # noqa: BLE001
            return False, str(e)

    def tools(self):
        return self.bind_tools([
            ToolSpec(name="docker.list",
                     description="List Docker containers (running by default).",
                     params=[ToolParam("all", "boolean", "include stopped containers")],
                     returns="value=text table; data.containers",
                     examples=["list docker containers", "what containers are running",
                               "show my docker"],
                     side_effects=False, handler=self._list),
            ToolSpec(name="docker.start",
                     description="Start a container by name or ID.",
                     params=[ToolParam("container", "string", "name or ID", required=True)],
                     returns="value=status", handler=self._start),
            ToolSpec(name="docker.stop",
                     description="Stop a container by name or ID.",
                     params=[ToolParam("container", "string", "name or ID", required=True)],
                     returns="value=status", handler=self._stop),
            ToolSpec(name="docker.logs",
                     description="Read the recent logs of a container.",
                     params=[ToolParam("container", "string", "name or ID", required=True),
                             ToolParam("tail", "integer", "lines (default 50)")],
                     returns="value=log text",
                     side_effects=False, handler=self._logs),
        ])

    # ── CLI fallback helper ────────────────────────────────────────────────────
    @staticmethod
    def _cli(args: list[str], timeout: int = 30) -> ToolResult:
        try:
            out = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
        except FileNotFoundError:
            return ToolResult.fail("docker not installed")
        except subprocess.TimeoutExpired:
            return ToolResult.fail("docker command timed out")
        if out.returncode != 0:
            return ToolResult.fail(out.stderr.strip() or "docker error")
        return ToolResult.success(value=out.stdout.strip(), summary=out.stdout.strip()[:200])

    # ── handlers ──────────────────────────────────────────────────────────────
    def _list(self, all: bool = False) -> ToolResult:  # noqa: A002 — matches param name
        if self.client:
            try:
                conts = self.client.containers.list(all=bool(all))
            except Exception as e:  # noqa: BLE001
                return ToolResult.fail(str(e))
            items = [{"name": c.name, "image": (c.image.tags or ["?"])[0], "status": c.status}
                     for c in conts]
            lines = [f"{c['name']:24s} {c['status']:10s} {c['image']}" for c in items] or ["(none)"]
            return ToolResult.success(value="\n".join(lines), summary=f"{len(items)} containers.",
                                      containers=items)
        args = ["ps", "--format", "{{json .}}"]
        if all:
            args.insert(1, "-a")
        res = self._cli(args)
        return res

    def _start(self, container: str) -> ToolResult:
        if self.client:
            try:
                self.client.containers.get(container).start()
                return ToolResult.success(value="started", summary=f"Started {container}.")
            except Exception as e:  # noqa: BLE001
                return ToolResult.fail(str(e))
        return self._cli(["start", container])

    def _stop(self, container: str) -> ToolResult:
        if self.client:
            try:
                self.client.containers.get(container).stop()
                return ToolResult.success(value="stopped", summary=f"Stopped {container}.")
            except Exception as e:  # noqa: BLE001
                return ToolResult.fail(str(e))
        return self._cli(["stop", container])

    def _logs(self, container: str, tail: int = 50) -> ToolResult:
        if self.client:
            try:
                logs = self.client.containers.get(container).logs(tail=int(tail)).decode("utf-8", "replace")
                return ToolResult.success(value=logs, summary=f"Logs for {container}.")
            except Exception as e:  # noqa: BLE001
                return ToolResult.fail(str(e))
        return self._cli(["logs", "--tail", str(tail), container])
