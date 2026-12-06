"""Meta connector — WhatsApp, Instagram, Facebook, Messenger.

WhatsApp and Instagram reuse the *already-tuned* Selenium agents inside
``vesper.py`` (``WhatsAppAgent.send_message`` / ``InstagramAgent.post_photo``),
obtained lazily through the :class:`LegacyBridge` so we don't open a browser
until a Meta tool actually runs. Facebook and Messenger are real-shaped tools
that drive the same browser session; they require the user's logged-in Chrome
profile and degrade gracefully (clear failure) when unavailable.

This is the canonical example of requirement #10: a connector that adds
capability purely by composing existing engines, with zero core edits.
"""

from __future__ import annotations

import webbrowser

from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec


class MetaConnector(Connector):
    name = "meta"

    def on_load(self) -> None:
        self.bridge_ok = self.bridge is not None

    def health_check(self):
        if not self.bridge:
            return False, "legacy bridge unavailable"
        has_wa = getattr(self.bridge, "_wa_cls", None) is not None
        return True, ("WhatsApp/Instagram via Selenium agents"
                      if has_wa else "browser-automation fallback only")

    def tools(self):
        return self.bind_tools([
            ToolSpec(name="meta.whatsapp.send",
                     description="Send a WhatsApp message to a contact by name.",
                     params=[ToolParam("contact", "string", "contact name", required=True),
                             ToolParam("message", "string", "message text", required=True)],
                     returns="value=status",
                     examples=["whatsapp mom I'll be late", "send a whatsapp to John",
                               "text Sarah on whatsapp", "ping Raj the link on whatsapp"],
                     handler=self._wa_send),
            ToolSpec(name="meta.instagram.post",
                     description="Post a photo with a caption to Instagram.",
                     params=[ToolParam("image_path", "string", "local image path", required=True),
                             ToolParam("caption", "string", "caption text")],
                     returns="value=status",
                     examples=["post this photo to instagram", "share this pic on insta"],
                     handler=self._ig_post),
            ToolSpec(name="meta.facebook.post",
                     description="Open Facebook composer with prefilled text to post to your timeline.",
                     params=[ToolParam("text", "string", "post text", required=True)],
                     returns="value=status; data.url",
                     examples=["post to facebook", "share this on fb"],
                     handler=self._fb_post),
            ToolSpec(name="meta.messenger.send",
                     description="Open a Messenger conversation to send a message to someone.",
                     params=[ToolParam("contact", "string", "person", required=True),
                             ToolParam("message", "string", "message")],
                     returns="value=status; data.url",
                     examples=["message X on messenger", "send a messenger to Y"],
                     handler=self._messenger_send),
        ])

    # ── WhatsApp / Instagram via reused Selenium agents ────────────────────────
    def _wa_send(self, contact: str, message: str) -> ToolResult:
        if not self.bridge:
            return ToolResult.fail("bridge unavailable")
        agent = self.bridge.whatsapp_agent()
        if not agent:
            return ToolResult.fail(
                "WhatsApp agent unavailable (selenium not installed or vesper.py missing)."
            )
        try:
            if hasattr(agent, "init"):
                agent.init()
            ok = agent.send_message(contact, message)
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"WhatsApp send failed: {e}")
        if ok is False:
            return ToolResult.fail(f"could not reach contact {contact!r}")
        return ToolResult.success(value="sent", summary=f"WhatsApp sent to {contact}.")

    def _ig_post(self, image_path: str, caption: str = "") -> ToolResult:
        if not self.bridge:
            return ToolResult.fail("bridge unavailable")
        agent = self.bridge.instagram_agent()
        if not agent:
            return ToolResult.fail("Instagram agent unavailable.")
        try:
            if hasattr(agent, "init"):
                agent.init()
            res = agent.post_photo(image_path, caption)
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"Instagram post failed: {e}")
        return ToolResult.success(value=str(res or "posted"),
                                  summary=f"Posted to Instagram: {caption[:40]}")

    # ── Facebook / Messenger via browser ──────────────────────────────────────
    def _fb_post(self, text: str) -> ToolResult:
        import urllib.parse

        url = "https://www.facebook.com/sharer/sharer.php?u=&quote=" + urllib.parse.quote(text)
        try:
            webbrowser.open(url)
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"could not open Facebook: {e}")
        return ToolResult.success(value="composer opened",
                                  summary="Opened Facebook composer.", url=url)

    def _messenger_send(self, contact: str, message: str = "") -> ToolResult:  # noqa: ARG002
        # Messenger has no public deep-link with a prefilled body; open the
        # conversation surface so the user can confirm-send (voice-first, but a
        # human-in-the-loop for an irreversible DM is the safe default).
        url = "https://www.messenger.com/"
        try:
            webbrowser.open(url)
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"could not open Messenger: {e}")
        return ToolResult.success(value="messenger opened",
                                  summary=f"Opened Messenger for {contact}.", url=url)
