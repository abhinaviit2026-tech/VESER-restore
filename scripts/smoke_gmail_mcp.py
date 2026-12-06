"""Read-only check of the installed Gmail MCP server and OAuth session."""

from __future__ import annotations

import re

from vesper_os.core.manager import MCPManager
from vesper_os.core.registry import ToolRegistry


def main() -> None:
    manager = MCPManager(ToolRegistry())
    manager._discover_external(None)
    manager.mount_external()
    try:
        names = manager.registry.names()
        required = {"ext.gmail.search_emails", "ext.gmail.read_email",
                    "ext.gmail.draft_email", "ext.gmail.send_email"}
        assert required.issubset(names), "Gmail MCP tools did not mount"
        result = manager.execute("ext.gmail.search_emails",
                                 {"query": "in:inbox", "maxResults": 1})
        assert result.ok, f"Gmail search failed: {result.error}"
        message_ids = re.findall(r"(?m)^ID:\s*([a-fA-F0-9]+)\s*$", str(result.value or ""))
        if message_ids:
            email = manager.execute("ext.gmail.read_email", {"messageId": message_ids[0]})
            assert email.ok and email.value, f"Gmail read failed: {email.error}"
        print(f"gmail_mcp_ok tools={len([name for name in names if name.startswith('ext.gmail.')])} "
              f"read_checked={bool(message_ids)}")
    finally:
        manager._hub.stop_all()


if __name__ == "__main__":
    main()
