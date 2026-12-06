"""Connector contract — the plugin interface every integration implements.

A *connector* is a self-contained plugin that exposes one or more *tools*. Each
tool has a JSON-schema-style parameter spec and a Python handler that returns a
:class:`ToolResult`. The framework discovers connectors by scanning the
``connectors/`` package for manifests, so a new integration is added by dropping
a folder in — no core file is edited.

The shapes here are deliberately compatible with two things at once:

* Google Gemini *function calling* — :meth:`ToolSpec.to_gemini_declaration`
  emits the exact ``{"name","description","parameters":{...}}`` shape the
  monolith already feeds to ``genai.GenerativeModel(tools=...)``
  (see ``vesper.py`` ``vesper_TOOLS``).
* The Model Context Protocol — ``ToolSpec`` maps cleanly onto an MCP
  ``Tool`` (name / description / ``inputSchema``), and :class:`ToolResult`
  onto an MCP ``CallToolResult``.
"""

from __future__ import annotations

import inspect
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable

# JSON-schema primitive types we accept in a parameter spec.
_JSON_TYPES = {"string", "integer", "number", "boolean", "array", "object"}


@dataclass
class ToolParam:
    """One parameter of a tool, expressed in a JSON-schema-friendly way."""

    name: str
    type: str = "string"
    description: str = ""
    required: bool = False
    enum: list | None = None
    items: dict | None = None          # for type == "array": the element schema
    default: Any = None

    def __post_init__(self) -> None:
        if self.type not in _JSON_TYPES:
            raise ValueError(
                f"ToolParam {self.name!r}: type {self.type!r} not one of {_JSON_TYPES}"
            )

    def to_schema(self) -> dict:
        schema: dict[str, Any] = {"type": self.type}
        if self.description:
            schema["description"] = self.description
        if self.enum:
            schema["enum"] = list(self.enum)
        if self.type == "array" and self.items:
            schema["items"] = self.items
        return schema


@dataclass
class ToolResult:
    """The return value of every tool handler.

    Attributes
    ----------
    ok:
        Whether the tool succeeded. A handler should *return* a failed result
        rather than raise, so the executor can apply ``on_error`` policy.
    value:
        The primary output. Referenceable downstream as ``${step.value}``.
    data:
        Named secondary outputs. Each key is referenceable as ``${step.<key>}``
        (e.g. ``data["url"]`` → ``${step1.url}``).
    summary:
        Short, human/voice-friendly description of what happened.
    error:
        Failure reason when ``ok`` is False.
    """

    ok: bool = True
    value: Any = None
    data: dict[str, Any] = field(default_factory=dict)
    summary: str = ""
    error: str | None = None

    @classmethod
    def fail(cls, error: str, summary: str = "") -> "ToolResult":
        return cls(ok=False, error=error, summary=summary or error)

    @classmethod
    def success(cls, value: Any = None, summary: str = "", **data: Any) -> "ToolResult":
        return cls(ok=True, value=value, summary=summary, data=data)

    def field_get(self, name: str) -> Any:
        """Resolve a ``${step.<name>}`` reference against this result."""
        if name == "value":
            return self.value
        if name in self.data:
            return self.data[name]
        if name in ("summary", "error"):
            return getattr(self, name)
        # Fall back to the primary value so simple chains ``${step1.x}`` still
        # work when a handler only set ``value``.
        return self.value


@dataclass
class ToolSpec:
    """Declarative description of a single callable tool."""

    name: str                                   # globally unique "<connector>.<tool>"
    description: str
    handler: Callable[..., ToolResult]
    params: list[ToolParam] = field(default_factory=list)
    returns: str = ""                           # NL desc of outputs → helps the planner chain
    examples: list[str] = field(default_factory=list)   # paraphrases → semantic index
    side_effects: bool = True                   # False ⇒ safe to really run in dry-run
    tags: list[str] = field(default_factory=list)
    connector: str = ""                         # filled in by the registry on register

    def __post_init__(self) -> None:
        if "." not in self.name:
            raise ValueError(
                f"Tool name {self.name!r} must be namespaced '<connector>.<tool>'."
            )
        if not callable(self.handler):
            raise ValueError(f"Tool {self.name!r} handler is not callable.")

    # ── routing helpers ──────────────────────────────────────────────────────
    def index_text(self) -> str:
        """Text embedded for semantic routing — description + paraphrases."""
        parts = [self.name.replace(".", " "), self.description]
        parts.extend(self.examples)
        parts.extend(self.tags)
        return " . ".join(p for p in parts if p)

    def catalog_line(self) -> str:
        """Compact one-liner handed to the planner LLM."""
        ps = ", ".join(
            f"{p.name}:{p.type}{'*' if p.required else ''}" for p in self.params
        ) or "—"
        line = f"- {self.name}: {self.description} | args: {ps}"
        if self.returns:
            line += f" | returns: {self.returns}"
        return line

    # ── interop ──────────────────────────────────────────────────────────────
    def to_gemini_declaration(self) -> dict:
        """Emit the Gemini function-calling declaration shape (vesper_TOOLS)."""
        props = {p.name: p.to_schema() for p in self.params}
        required = [p.name for p in self.params if p.required]
        decl: dict[str, Any] = {
            # Gemini fn names must match ``^[a-zA-Z0-9_-]+$`` — dots are illegal,
            # so we expose the tool with '.' → '__'. The planner path doesn't
            # rely on this; it's here for native fn-calling interop.
            "name": self.name.replace(".", "__"),
            "description": self.description,
            "parameters": {"type": "object", "properties": props},
        }
        if required:
            decl["parameters"]["required"] = required
        return decl

    def to_mcp_tool(self) -> dict:
        """Emit an MCP ``Tool`` object (name / description / inputSchema)."""
        props = {p.name: p.to_schema() for p in self.params}
        required = [p.name for p in self.params if p.required]
        schema: dict[str, Any] = {"type": "object", "properties": props}
        if required:
            schema["required"] = required
        return {"name": self.name, "description": self.description, "inputSchema": schema}

    def validate_args(self, args: dict) -> tuple[bool, str]:
        """Light validation: required present, no unknown keys, enums honoured.

        Type coercion is intentionally lenient — voice/LLM args arrive as
        strings often enough that strict typing causes more harm than good.
        References like ``${step1.url}`` are treated as satisfying any type.
        """
        names = {p.name for p in self.params}
        for p in self.params:
            if p.required and p.name not in args:
                return False, f"missing required arg '{p.name}'"
        for key in args:
            if key not in names:
                return False, f"unknown arg '{key}'"
        for p in self.params:
            if p.enum and p.name in args:
                v = args[p.name]
                if isinstance(v, str) and "${" in v:
                    continue  # unresolved reference, checked at run time
                if v not in p.enum:
                    return False, f"arg '{p.name}'={v!r} not in {p.enum}"
        return True, ""


class Connector(ABC):
    """Base class for every in-process connector.

    Lifecycle: ``__init__`` is cheap (store deps only). Heavy work — building API
    clients, opening Selenium drivers, refreshing OAuth — happens in
    :meth:`on_load`, which the manager calls lazily the first time one of the
    connector's tools is executed.
    """

    #: Stable identifier; defaults to the manifest name when loaded.
    name: str = ""
    #: Whether the connector needs credentials to do anything useful.
    requires_auth: bool = False

    def __init__(self, *, settings=None, secrets=None, bridge=None):
        self.settings = settings
        self.secrets = secrets
        self.bridge = bridge          # LegacyBridge → access to gemini/tts/memory/agents
        self._loaded = False

    # ── required ────────────────────────────────────────────────────────────
    @abstractmethod
    def tools(self) -> list[ToolSpec]:
        """Return the tools this connector exposes."""

    # ── optional lifecycle hooks ──────────────────────────────────────────────
    def on_load(self) -> None:
        """Build clients / sessions. Called once before first execution."""

    def on_unload(self) -> None:
        """Tear down sessions (close Selenium drivers, HTTP sessions, …)."""

    def health_check(self) -> tuple[bool, str]:
        """Report whether the connector is usable (e.g. creds present).

        Returns ``(ok, message)``. The default reports healthy; connectors that
        need credentials should override and check their secrets.
        """
        return True, "ok"

    # ── helpers for subclasses ────────────────────────────────────────────────
    def require_secret(self, *keys: str) -> str | tuple[str, ...]:
        """Fetch one or more required secrets, raising :class:`AuthError`."""
        from .errors import AuthError

        if self.secrets is None:
            raise AuthError(self.name, "secret store unavailable")
        vals = []
        for k in keys:
            v = self.secrets.get(self.name, k)
            if not v:
                raise AuthError(
                    self.name,
                    f"set VESPER_{self.name.upper()}_{k.upper()} in your environment/.env.",
                )
            vals.append(v)
        return vals[0] if len(vals) == 1 else tuple(vals)

    def optional_secret(self, key: str, default: str = "") -> str:
        if self.secrets is None:
            return default
        return self.secrets.get(self.name, key) or default

    def bind_tools(self, specs: list[ToolSpec]) -> list[ToolSpec]:
        """Stamp each spec with this connector's name (called by ``tools``)."""
        for s in specs:
            s.connector = self.name
        return specs

    @staticmethod
    def handler_accepts(handler: Callable) -> set[str]:
        """Parameter names a handler accepts (for arg filtering)."""
        try:
            sig = inspect.signature(handler)
        except (TypeError, ValueError):
            return set()
        return {
            n
            for n, p in sig.parameters.items()
            if p.kind
            in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
        }
