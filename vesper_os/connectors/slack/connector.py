"""Slack connector — Web API via a bot token.

Auth: ``VESPER_SLACK_BOT_TOKEN`` (an ``xoxb-`` bot token with at least
``chat:write`` and ``channels:read``). A default channel can be set with
``VESPER_SLACK_DEFAULT_CHANNEL`` (e.g. ``#general``). Channel names are resolved
to IDs automatically.
"""

from __future__ import annotations

from vesper_os.connectors._http import HttpClient, HttpError
from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec


class SlackConnector(Connector):
    name = "slack"
    requires_auth = True

    def on_load(self) -> None:
        self._token = self.optional_secret("BOT_TOKEN")
        self.default_channel = self.optional_secret("DEFAULT_CHANNEL", "#general")
        self.http = None
        self._chan_cache: dict[str, str] = {}
        if self._token:
            self.http = HttpClient(
                base_url="https://slack.com/api",
                headers={"Authorization": f"Bearer {self._token}",
                         "Content-Type": "application/json; charset=utf-8"},
            )

    def health_check(self):
        if not self._token:
            return False, "set VESPER_SLACK_BOT_TOKEN (xoxb-…)"
        try:
            resp = self.http.post("/auth.test", json={})
            if resp.get("ok"):
                return True, f"connected as {resp.get('user')} in {resp.get('team')}"
            return False, resp.get("error", "auth.test failed")
        except Exception as e:  # noqa: BLE001
            return False, str(e)

    def tools(self):
        return self.bind_tools([
            ToolSpec(name="slack.post",
                     description="Post a message to a Slack channel.",
                     params=[ToolParam("text", "string", "message text", required=True),
                             ToolParam("channel", "string", "#channel or ID (optional if default set)")],
                     returns="value=permalink; data.ts, data.channel",
                     examples=["post this to slack", "tell the team on slack",
                               "share it in #engineering", "message my team on slack"],
                     handler=self._post),
            ToolSpec(name="slack.read",
                     description="Read the most recent messages from a Slack channel.",
                     params=[ToolParam("channel", "string", "#channel or ID"),
                             ToolParam("k", "integer", "how many (default 10)")],
                     returns="value=text of messages; data.messages",
                     examples=["what's the latest in #general", "read slack messages"],
                     side_effects=False, handler=self._read),
        ])

    # ── helpers ───────────────────────────────────────────────────────────────
    def _resolve_channel(self, channel: str) -> str:
        channel = channel or self.default_channel
        if channel.startswith(("C", "G", "D")) and " " not in channel and not channel.startswith("#"):
            return channel  # already an ID
        name = channel.lstrip("#")
        if name in self._chan_cache:
            return self._chan_cache[name]
        cursor = ""
        for _ in range(10):
            resp = self.http.get("/conversations.list",
                                 params={"limit": 200, "cursor": cursor,
                                         "types": "public_channel,private_channel"})
            if not resp.get("ok"):
                break
            for ch in resp.get("channels", []):
                self._chan_cache[ch["name"]] = ch["id"]
            if name in self._chan_cache:
                return self._chan_cache[name]
            cursor = resp.get("response_metadata", {}).get("next_cursor", "")
            if not cursor:
                break
        # Fall back to passing the raw name (works if the bot was invited).
        return channel

    def _guard(self):
        if not self.http:
            return ToolResult.fail("Slack not configured: set VESPER_SLACK_BOT_TOKEN.")
        return None

    # ── handlers ──────────────────────────────────────────────────────────────
    def _post(self, text: str, channel: str = "") -> ToolResult:
        if (g := self._guard()):
            return g
        try:
            ch = self._resolve_channel(channel)
            resp = self.http.post("/chat.postMessage", json={"channel": ch, "text": text})
        except HttpError as e:
            return ToolResult.fail(str(e))
        if not resp.get("ok"):
            return ToolResult.fail(f"slack: {resp.get('error')}")
        ts, ch_id = resp.get("ts"), resp.get("channel")
        link = ""
        try:
            pl = self.http.get("/chat.getPermalink", params={"channel": ch_id, "message_ts": ts})
            link = pl.get("permalink", "")
        except Exception:  # noqa: BLE001
            pass
        return ToolResult.success(value=link or f"posted to {channel or self.default_channel}",
                                  summary=f"Posted to {channel or self.default_channel}.",
                                  ts=ts, channel=ch_id, url=link)

    def _read(self, channel: str = "", k: int = 10) -> ToolResult:
        if (g := self._guard()):
            return g
        try:
            ch = self._resolve_channel(channel)
            resp = self.http.get("/conversations.history",
                                 params={"channel": ch, "limit": int(k or 10)})
        except HttpError as e:
            return ToolResult.fail(str(e))
        if not resp.get("ok"):
            return ToolResult.fail(f"slack: {resp.get('error')}")
        msgs = [m.get("text", "") for m in resp.get("messages", [])]
        return ToolResult.success(value="\n".join(msgs), summary=f"{len(msgs)} messages.",
                                  messages=msgs)
