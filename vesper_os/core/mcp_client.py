"""External MCP server adapter (stdio JSON-RPC).

This is the "hybrid" half of VESPER OS's MCP support: besides in-process Python
connectors, the framework can spawn *external* Model Context Protocol servers
(the kind distributed as ``uvx mcp-server-fetch`` or
``npx @modelcontextprotocol/server-...``), speak JSON-RPC 2.0 to them over
stdin/stdout, enumerate their tools, and proxy calls. Those tools register into
the same :class:`~vesper_os.core.registry.ToolRegistry` as everything else, so
the planner treats them identically — only the name is namespaced
``ext.<server>.<tool>``.

The protocol implemented here follows the MCP stdio transport:
``initialize`` → ``notifications/initialized`` → ``tools/list`` → ``tools/call``.
Each JSON-RPC message is newline-delimited UTF-8 JSON.
"""

from __future__ import annotations

import json
import logging
import subprocess
import threading
from typing import Any

from .connector import ToolParam, ToolResult, ToolSpec
from .errors import MCPProtocolError

log = logging.getLogger("vesper_os.mcp_client")

PROTOCOL_VERSION = "2024-11-05"


class MCPStdioClient:
    """A client for a single external stdio MCP server process."""

    def __init__(self, name: str, command: list[str], env: dict | None = None,
                 cwd: str | None = None, timeout: float = 30.0):
        self.name = name
        self.command = command
        self.env = env or {}
        self.cwd = cwd
        self.timeout = timeout
        self._proc: subprocess.Popen | None = None
        self._id = 0
        self._lock = threading.Lock()
        self._started = False

    # ── lifecycle ─────────────────────────────────────────────────────────────
    def start(self) -> None:
        if self._started:
            return
        import os

        full_env = {**os.environ, **self.env}
        try:
            self._proc = subprocess.Popen(
                self.command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=self.cwd,
                env=full_env,
                text=True,
                bufsize=1,
                encoding="utf-8",
            )
        except FileNotFoundError as e:
            raise MCPProtocolError(
                f"MCP server {self.name!r}: command not found: {self.command[0]!r}"
            ) from e

        # Handshake.
        self._rpc(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "clientInfo": {"name": "vesper-os", "version": "1.0.0"},
            },
        )
        self._notify("notifications/initialized", {})
        self._started = True
        log.info("MCP server %r started: %s", self.name, " ".join(self.command))

    def stop(self) -> None:
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                self._proc.kill()
        self._started = False

    # ── tools ─────────────────────────────────────────────────────────────────
    def list_tools(self) -> list[ToolSpec]:
        """Enumerate remote tools and wrap each as a proxy :class:`ToolSpec`."""
        if not self._started:
            self.start()
        result = self._rpc("tools/list", {})
        specs: list[ToolSpec] = []
        for tool in result.get("tools", []):
            specs.append(self._wrap_tool(tool))
        return specs

    def _wrap_tool(self, tool: dict) -> ToolSpec:
        remote_name = tool["name"]
        local_name = f"ext.{self.name}.{remote_name}"
        schema = tool.get("inputSchema") or {}
        props = schema.get("properties") or {}
        required = set(schema.get("required") or [])
        params = [
            ToolParam(
                name=pname,
                type=pdef.get("type", "string"),
                description=pdef.get("description", ""),
                required=pname in required,
                enum=pdef.get("enum"),
                items=pdef.get("items"),
            )
            for pname, pdef in props.items()
        ]

        def handler(_remote=remote_name, **args) -> ToolResult:
            return self.call_tool(_remote, args)

        return ToolSpec(
            name=local_name,
            description=tool.get("description", f"External MCP tool {remote_name}"),
            handler=handler,
            params=params,
            returns="external MCP tool result text in value",
            tags=["mcp", "external", self.name],
        )

    def call_tool(self, remote_name: str, args: dict) -> ToolResult:
        if not self._started:
            self.start()
        try:
            result = self._rpc("tools/call", {"name": remote_name, "arguments": args})
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"MCP {self.name}.{remote_name} failed: {e}")
        # MCP returns {"content": [{"type":"text","text":...}, ...], "isError": bool}
        is_error = bool(result.get("isError"))
        text_parts = [
            c.get("text", "")
            for c in result.get("content", [])
            if c.get("type") == "text"
        ]
        text = "\n".join(p for p in text_parts if p)
        # Some older MCP servers return errors as plain text without isError.
        if is_error or text.startswith("Error: "):
            return ToolResult.fail(text or "remote tool reported an error")
        return ToolResult.success(value=text, summary=text[:200], raw=result)

    # ── JSON-RPC plumbing ─────────────────────────────────────────────────────
    def _next_id(self) -> int:
        self._id += 1
        return self._id

    def _send(self, payload: dict) -> None:
        assert self._proc and self._proc.stdin
        line = json.dumps(payload, ensure_ascii=False)
        self._proc.stdin.write(line + "\n")
        self._proc.stdin.flush()

    def _notify(self, method: str, params: dict) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _rpc(self, method: str, params: dict) -> dict:
        with self._lock:
            if not self._proc or self._proc.poll() is not None:
                raise MCPProtocolError(f"MCP server {self.name!r} is not running.")
            req_id = self._next_id()
            self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
            # Read until we get the response with our id (skipping notifications).
            assert self._proc.stdout
            while True:
                line = self._proc.stdout.readline()
                if not line:
                    err = ""
                    if self._proc.stderr:
                        err = self._proc.stderr.read() or ""
                    raise MCPProtocolError(
                        f"MCP server {self.name!r} closed the connection. {err.strip()}"
                    )
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    # Non-JSON chatter on stdout — ignore.
                    continue
                if msg.get("id") != req_id:
                    continue  # a notification or a different response
                if "error" in msg:
                    raise MCPProtocolError(
                        f"{self.name}.{method}: {msg['error'].get('message', msg['error'])}"
                    )
                return msg.get("result", {})


class ExternalMCPHub:
    """Manages a collection of external MCP servers declared in ``servers.json``."""

    def __init__(self):
        self._clients: dict[str, MCPStdioClient] = {}

    def add(self, name: str, command: list[str], env: dict | None = None,
            cwd: str | None = None) -> MCPStdioClient:
        client = MCPStdioClient(name, command, env=env, cwd=cwd)
        self._clients[name] = client
        return client

    def get(self, name: str) -> MCPStdioClient | None:
        return self._clients.get(name)

    def all(self) -> list[MCPStdioClient]:
        return list(self._clients.values())

    def stop_all(self) -> None:
        for c in self._clients.values():
            try:
                c.stop()
            except Exception:  # noqa: BLE001
                pass
