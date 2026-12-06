"""Native deterministic desktop launcher tools."""

from __future__ import annotations

import json

from desktop_launcher import DesktopLauncher
from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec


class DesktopConnector(Connector):
    name = "desktop"

    def on_load(self) -> None:
        self.launcher = DesktopLauncher()

    def health_check(self):
        return True, "native launcher ready"

    def tools(self):
        return self.bind_tools([
            ToolSpec(
                name="desktop.open",
                description=(
                    "Open an installed Windows app, Start Menu app, website alias, "
                    "URL, file, or folder without using an online planner."
                ),
                params=[
                    ToolParam("target", "string", "app name, website, URL, file, or folder", required=True),
                    ToolParam(
                        "preferred_kind", "string", "how to interpret an ambiguous target",
                        enum=["auto", "app", "website"], default="auto",
                    ),
                ],
                returns="value=human result; data.kind, data.target, data.resolved",
                examples=[
                    "open chrome", "youtube kholo", "calculator khol do",
                    "open example.com", "open my downloads folder",
                ],
                handler=self._open,
            ),
            ToolSpec(
                name="desktop.catalog",
                description="List app aliases, website aliases, and target types Vesper can open directly.",
                params=[],
                returns="value=JSON catalog",
                examples=["what apps can you open", "show launch targets"],
                side_effects=False,
                handler=self._catalog,
            ),
        ])

    def _open(self, target: str, preferred_kind: str = "auto") -> ToolResult:
        result = self.launcher.open_target(target, preferred_kind or "auto")
        if not result.ok:
            return ToolResult.fail(result.message)
        return ToolResult.success(
            value=result.message,
            summary=result.message,
            kind=result.kind,
            target=result.target,
            resolved=result.resolved,
        )

    def _catalog(self) -> ToolResult:
        catalog = self.launcher.catalog()
        return ToolResult.success(
            value=json.dumps(catalog, ensure_ascii=False),
            summary=(
                f"{len(catalog['apps'])} app aliases and "
                f"{len(catalog['websites'])} website aliases available."
            ),
            catalog=catalog,
        )
