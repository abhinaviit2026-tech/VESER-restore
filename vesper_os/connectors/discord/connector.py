"""Discord connector — post messages via a webhook (simplest) or a bot token.

Auth (either works):
  * ``VESPER_DISCORD_WEBHOOK_URL`` — a channel webhook URL (no bot needed), or
  * ``VESPER_DISCORD_BOT_TOKEN`` + ``VESPER_DISCORD_CHANNEL_ID`` for the Bot API.
"""

from __future__ import annotations

from vesper_os.connectors._http import HttpClient, HttpError
from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec


class DiscordConnector(Connector):
    name = "discord"
    requires_auth = True

    def on_load(self) -> None:
        self.webhook = self.optional_secret("WEBHOOK_URL")
        self.bot_token = self.optional_secret("BOT_TOKEN")
        self.channel_id = self.optional_secret("CHANNEL_ID")
        self.http = HttpClient()

    def health_check(self):
        if self.webhook:
            return True, "webhook configured"
        if self.bot_token and self.channel_id:
            return True, "bot token configured"
        return False, "set VESPER_DISCORD_WEBHOOK_URL (or BOT_TOKEN + CHANNEL_ID)"

    def tools(self):
        return self.bind_tools([
            ToolSpec(name="discord.send",
                     description="Send a message to a Discord channel.",
                     params=[ToolParam("content", "string", "message text", required=True),
                             ToolParam("username", "string", "override webhook display name")],
                     returns="value=status",
                     examples=["post this to discord", "tell my discord server",
                               "announce it on discord"],
                     handler=self._send),
        ])

    def _send(self, content: str, username: str = "") -> ToolResult:
        try:
            if self.webhook:
                payload = {"content": content}
                if username:
                    payload["username"] = username
                self.http.post(self.webhook, json=payload)
            elif self.bot_token and self.channel_id:
                self.http.session.headers.update({"Authorization": f"Bot {self.bot_token}"})
                self.http.post(
                    f"https://discord.com/api/v10/channels/{self.channel_id}/messages",
                    json={"content": content},
                )
            else:
                return ToolResult.fail("Discord not configured (webhook or bot token).")
        except HttpError as e:
            return ToolResult.fail(str(e))
        return ToolResult.success(value="sent", summary="Posted to Discord.")
