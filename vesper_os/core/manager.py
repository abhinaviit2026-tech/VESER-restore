"""MCPManager — the central registry/loader/executor of connectors and tools.

Responsibilities (requirement #2: *dynamically register, load, unload and
execute MCP tools*):

* **discover()** — scan the ``connectors/`` package for manifests and the
  ``external/servers.json`` file for external MCP servers. Cheap: only manifests
  are imported, not connector implementations.
* **load()/unload()/reload()** — manage connector lifecycle and (un)register
  their tools in the :class:`ToolRegistry`.
* **ensure_loaded()** — lazy-load the connector that owns a tool the first time
  that tool is executed.
* **execute()** — run a tool by name, honouring dry-run for side-effecting tools.
* **health()** — per-connector readiness (credentials present, etc.).
"""

from __future__ import annotations

import importlib
import inspect
import json
import logging
import pkgutil
from pathlib import Path
from typing import Any

from .connector import Connector, ToolResult, ToolSpec
from .errors import ConnectorLoadError, ToolNotFoundError
from .manifest import Manifest
from .mcp_client import ExternalMCPHub
from .registry import ToolRegistry

log = logging.getLogger("vesper_os.manager")


class MCPManager:
    def __init__(self, registry: ToolRegistry, *, settings=None, secrets=None, bridge=None):
        self.registry = registry
        self.settings = settings
        self.secrets = secrets
        self.bridge = bridge
        self._manifests: dict[str, Manifest] = {}
        self._loaded: dict[str, Connector] = {}
        self._tool_owner: dict[str, str] = {}     # tool name → connector name
        self._hub = ExternalMCPHub()

    # ── discovery ─────────────────────────────────────────────────────────────
    def discover(self, connectors_pkg: str = "vesper_os.connectors",
                 external_file: str | Path | None = None) -> list[str]:
        """Find connector manifests + external servers. Returns connector names."""
        found = self._discover_connectors(connectors_pkg)
        self._discover_external(external_file)
        return found

    def _discover_connectors(self, connectors_pkg: str) -> list[str]:
        try:
            pkg = importlib.import_module(connectors_pkg)
        except ModuleNotFoundError:
            log.warning("connectors package %r not found", connectors_pkg)
            return []
        names: list[str] = []
        for modinfo in pkgutil.iter_modules(pkg.__path__):
            if not modinfo.ispkg:
                continue
            man_mod = f"{connectors_pkg}.{modinfo.name}.manifest"
            try:
                mod = importlib.import_module(man_mod)
            except Exception as e:  # noqa: BLE001
                log.warning("skipping %s: manifest import failed: %s", modinfo.name, e)
                continue
            manifest = getattr(mod, "MANIFEST", None)
            if not isinstance(manifest, Manifest):
                log.warning("skipping %s: manifest.py has no MANIFEST", modinfo.name)
                continue
            if not manifest.enabled:
                log.info("connector %r disabled by manifest", manifest.name)
                continue
            self._manifests[manifest.name] = manifest
            names.append(manifest.name)
        log.info("discovered %d connectors: %s", len(names), ", ".join(sorted(names)))
        return names

    def _discover_external(self, external_file: str | Path | None) -> None:
        if external_file is None:
            external_file = Path(__file__).resolve().parent.parent / "external" / "servers.json"
        external_file = Path(external_file)
        if not external_file.exists():
            return
        try:
            data = json.loads(external_file.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            log.warning("could not read %s: %s", external_file, e)
            return
        for srv in data.get("servers", []):
            if not srv.get("enabled", True):
                continue
            name, command = srv.get("name"), srv.get("command")
            if not name or not command:
                continue
            # Keep local MCP server paths portable across VESER checkouts.
            project_root = str(external_file.resolve().parents[2])
            expand = lambda value: str(value).replace("${VESPER_PROJECT_ROOT}", project_root)
            resolved_command = [expand(part) for part in command]
            resolved_env = {key: expand(value) for key, value in (srv.get("env") or {}).items()}
            resolved_cwd = expand(srv["cwd"]) if srv.get("cwd") else None
            self._hub.add(name, resolved_command, env=resolved_env, cwd=resolved_cwd)
        log.info("declared %d external MCP servers", len(self._hub.all()))

    # ── eager / lazy loading ──────────────────────────────────────────────────
    def load_all(self, *, eager_only: bool = True, mount_external: bool = False) -> None:
        """Load connectors. By default loads non-lazy connectors eagerly.

        Lazy connectors are registered on first use via :meth:`ensure_loaded`.
        Pass ``eager_only=False`` to load everything up front (used by tests and
        ``--list-tools``).
        """
        for name, man in self._manifests.items():
            if eager_only and man.lazy:
                # Still register the tool→owner mapping without importing the
                # implementation, so ``ensure_loaded`` knows who to load. We do
                # this lazily by importing on demand, so nothing to do here.
                continue
            try:
                self.load(name)
            except Exception as e:  # noqa: BLE001
                log.warning("eager load of %r failed: %s", name, e)
        if mount_external:
            self.mount_external()

    def load(self, name: str) -> Connector:
        if name in self._loaded:
            return self._loaded[name]
        man = self._manifests.get(name)
        if not man:
            raise ConnectorLoadError(f"No manifest for connector {name!r}.")
        cls = man.load_class()
        connector: Connector = cls(settings=self.settings, secrets=self.secrets, bridge=self.bridge)
        if not connector.name:
            connector.name = man.name
        connector.requires_auth = man.auth != "none"
        try:
            connector.on_load()
            connector._loaded = True
            specs = connector.tools()
        except Exception as e:  # noqa: BLE001
            raise ConnectorLoadError(f"{name}: on_load/tools failed: {e}") from e
        for spec in specs:
            spec.connector = connector.name
            self.registry.register(connector.name, spec)
            self._tool_owner[spec.name] = connector.name
        self._loaded[name] = connector
        log.info("loaded connector %r (%d tools)", name, len(specs))
        return connector

    def unload(self, name: str) -> None:
        connector = self._loaded.pop(name, None)
        if not connector:
            return
        try:
            connector.on_unload()
        except Exception as e:  # noqa: BLE001
            log.warning("on_unload(%r) raised: %s", name, e)
        self.registry.unregister_connector(connector.name)
        self._tool_owner = {t: c for t, c in self._tool_owner.items() if c != connector.name}
        log.info("unloaded connector %r", name)

    def reload(self, name: str) -> Connector:
        self.unload(name)
        return self.load(name)

    def ensure_loaded(self, tool_name: str) -> None:
        """Lazy-load the connector owning ``tool_name`` if needed."""
        if self.registry.exists(tool_name):
            return
        connector_name = tool_name.split(".", 1)[0]
        # Map connector *prefix* to manifest name (they match by convention).
        if connector_name in self._manifests and connector_name not in self._loaded:
            self.load(connector_name)
            return
        # Some connectors expose multi-segment names (e.g. google.docs.create →
        # owner "google"). Try the manifest whose name is the first segment.
        for man_name in self._manifests:
            if tool_name.startswith(man_name + ".") and man_name not in self._loaded:
                self.load(man_name)
                if self.registry.exists(tool_name):
                    return

    # ── external MCP servers ──────────────────────────────────────────────────
    def mount_external(self) -> None:
        for client in self._hub.all():
            try:
                specs = client.list_tools()
            except Exception as e:  # noqa: BLE001
                log.warning("external MCP %r failed to mount: %s", client.name, e)
                continue
            owner = f"ext:{client.name}"
            for spec in specs:
                spec.connector = owner
                self.registry.register(owner, spec)
                self._tool_owner[spec.name] = owner
            log.info("mounted external MCP %r (%d tools)", client.name, len(specs))

    # ── execution ─────────────────────────────────────────────────────────────
    def execute(self, tool_name: str, args: dict[str, Any], *, dry_run: bool = False) -> ToolResult:
        log.debug("manager.execute selected tool=%r args=%r dry_run=%r", tool_name, args, dry_run)
        self.ensure_loaded(tool_name)
        if not self.registry.exists(tool_name):
            raise ToolNotFoundError(f"Tool {tool_name!r} is not available.")
        spec: ToolSpec = self.registry.get(tool_name)

        ok, msg = spec.validate_args(args)
        if not ok:
            return ToolResult.fail(f"{tool_name}: {msg}")

        if dry_run and spec.side_effects:
            return ToolResult.success(
                value=f"[dry-run] {tool_name}",
                summary=f"Would call {tool_name} with {args}",
                **_synthesize_stub(spec),
            )

        # Filter args to those the handler accepts (LLMs sometimes invent extras).
        accepted = Connector.handler_accepts(spec.handler)
        accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD
                             for p in inspect.signature(spec.handler).parameters.values())
        if accepted and not accepts_kwargs:
            call_args = {k: v for k, v in args.items() if k in accepted}
        else:
            call_args = args
        try:
            result = spec.handler(**call_args)
        except Exception as e:  # noqa: BLE001 — never let a connector crash the loop
            log.exception("tool %s raised", tool_name)
            return ToolResult.fail(f"{tool_name} raised: {e}")
        if not isinstance(result, ToolResult):
            # Be forgiving: wrap plain returns.
            result = ToolResult.success(value=result, summary=str(result)[:200])
        log.debug(
            "manager.execute returned tool=%r result=%r value=%r summary=%r",
            tool_name,
            result,
            result.value,
            result.summary,
        )
        return result

    # ── introspection ─────────────────────────────────────────────────────────
    def health(self) -> dict[str, tuple[bool, str]]:
        report: dict[str, tuple[bool, str]] = {}
        for name in self._manifests:
            try:
                connector = self.load(name)
                report[name] = connector.health_check()
            except Exception as e:  # noqa: BLE001
                report[name] = (False, str(e))
        return report

    @property
    def manifests(self) -> dict[str, Manifest]:
        return dict(self._manifests)

    @property
    def loaded(self) -> dict[str, Connector]:
        return dict(self._loaded)

    def shutdown(self) -> None:
        for name in list(self._loaded):
            self.unload(name)
        self._hub.stop_all()


def _synthesize_stub(spec: ToolSpec) -> dict:
    """Produce plausible named outputs for a dry-run so chaining still resolves.

    The planner often references ``${stepN.url}`` / ``${stepN.doc_link}``. We
    parse the tool's ``returns`` description for ``data.<key>`` mentions and
    emit placeholder values for them, so downstream ``${}`` refs don't break.
    """
    import re

    data: dict[str, Any] = {}
    for key in re.findall(r"data\.(\w+)", spec.returns or ""):
        data[key] = f"<{spec.name}.{key}>"
    # Common conventional keys planners reach for.
    for key in ("url", "link", "doc_link", "id", "path", "text"):
        if key in (spec.returns or "") and key not in data:
            data[key] = f"<{spec.name}.{key}>"
    return data
