"""Typed exceptions for VESPER OS.

Keeping these distinct lets the planner/executor and the connectors signal
*why* something failed (bad config vs. unknown tool vs. a transient API error)
so the spoken response and retry logic can react appropriately.
"""

from __future__ import annotations


class VesperOSError(Exception):
    """Base class for every error raised by the framework."""


class ConnectorError(VesperOSError):
    """A connector failed to load, configure, or execute."""


class ConnectorLoadError(ConnectorError):
    """Importing/instantiating a connector or its manifest failed."""


class ManifestError(VesperOSError):
    """A connector manifest is missing required fields or malformed."""


class ToolNotFoundError(VesperOSError):
    """A tool name was requested that is not present in the registry."""


class DuplicateToolError(VesperOSError):
    """Two connectors tried to register the same fully-qualified tool name."""


class AuthError(ConnectorError):
    """Required credentials are missing or invalid for a connector."""

    def __init__(self, connector: str, detail: str = ""):
        self.connector = connector
        msg = f"Authentication not configured for '{connector}'."
        if detail:
            msg += f" {detail}"
        super().__init__(msg)


class PlanError(VesperOSError):
    """The planner could not produce a valid plan from the utterance."""


class PlanValidationError(PlanError):
    """A produced plan referenced unknown tools or had a cyclic dependency."""


class ExecutionError(VesperOSError):
    """A plan failed irrecoverably during execution."""


class MCPProtocolError(VesperOSError):
    """An external stdio MCP server violated the JSON-RPC contract."""
