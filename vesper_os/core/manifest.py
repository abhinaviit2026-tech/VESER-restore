"""Connector manifests and discovery helpers.

A manifest is a lightweight, *cheap-to-import* description of a connector: its
name, where its class lives, what auth/secrets it needs, and whether it should
be loaded lazily. The manager reads manifests during ``discover()`` without
importing the (potentially heavy) connector implementation, so startup stays
fast even with dozens of integrations installed.

A connector package declares its manifest by exposing a module-level
``MANIFEST`` object in ``connectors/<name>/manifest.py``::

    from vesper_os.core.manifest import Manifest
    MANIFEST = Manifest(
        name="slack",
        version="1.0.0",
        connector_class="vesper_os.connectors.slack.connector:SlackConnector",
        description="Post messages and read channels in Slack.",
        auth="apikey",
        env_vars=["BOT_TOKEN"],
        pip_requires=["requests"],
    )
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Literal

from .errors import ConnectorLoadError, ManifestError

AuthKind = Literal["none", "apikey", "oauth"]


@dataclass
class Manifest:
    name: str
    version: str
    connector_class: str                       # "package.module:ClassName"
    description: str = ""
    auth: AuthKind = "none"
    env_vars: list[str] = field(default_factory=list)     # required secret field names
    oauth_scopes: list[str] = field(default_factory=list)
    pip_requires: list[str] = field(default_factory=list)
    lazy: bool = True
    enabled: bool = True
    tags: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.name:
            raise ManifestError("manifest is missing 'name'")
        if ":" not in self.connector_class:
            raise ManifestError(
                f"{self.name}: connector_class must be 'module.path:ClassName', "
                f"got {self.connector_class!r}"
            )

    def load_class(self):
        """Import and return the connector class referenced by the manifest."""
        module_path, _, cls_name = self.connector_class.partition(":")
        try:
            module = importlib.import_module(module_path)
        except Exception as e:  # noqa: BLE001 — surface any import failure uniformly
            raise ConnectorLoadError(
                f"{self.name}: cannot import {module_path!r}: {e}"
            ) from e
        try:
            return getattr(module, cls_name)
        except AttributeError as e:
            raise ConnectorLoadError(
                f"{self.name}: {module_path!r} has no class {cls_name!r}"
            ) from e

    @classmethod
    def from_dict(cls, d: dict) -> "Manifest":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in known})
