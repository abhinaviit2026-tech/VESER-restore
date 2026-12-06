"""Trello connector — REST API via key + token.

Auth: ``VESPER_TRELLO_KEY`` and ``VESPER_TRELLO_TOKEN``. A default list to drop
cards into can be set with ``VESPER_TRELLO_DEFAULT_LIST`` (a list ID).
"""

from __future__ import annotations

from vesper_os.connectors._http import HttpClient, HttpError
from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec


class TrelloConnector(Connector):
    name = "trello"
    requires_auth = True

    def on_load(self) -> None:
        self.key = self.optional_secret("KEY")
        self.token = self.optional_secret("TOKEN")
        self.default_list = self.optional_secret("DEFAULT_LIST")
        self.http = HttpClient(base_url="https://api.trello.com/1")

    def _auth(self) -> dict:
        return {"key": self.key, "token": self.token}

    def health_check(self):
        if not (self.key and self.token):
            return False, "set VESPER_TRELLO_KEY and VESPER_TRELLO_TOKEN"
        try:
            me = self.http.get("/members/me", params=self._auth())
            return True, f"authenticated as {me.get('username')}"
        except Exception as e:  # noqa: BLE001
            return False, str(e)

    def tools(self):
        return self.bind_tools([
            ToolSpec(name="trello.create_card",
                     description="Create a Trello card in a list.",
                     params=[ToolParam("name", "string", "card title", required=True),
                             ToolParam("desc", "string", "card description"),
                             ToolParam("list_id", "string", "target list ID (optional if default set)")],
                     returns="value=card url; data.url, data.id",
                     examples=["add a trello card for X", "create a trello task",
                               "put this on my trello board"],
                     handler=self._create_card),
            ToolSpec(name="trello.list_boards",
                     description="List your Trello boards.",
                     params=[],
                     returns="value=text list; data.boards",
                     examples=["what are my trello boards", "show my trello boards"],
                     side_effects=False, handler=self._list_boards),
        ])

    def _create_card(self, name: str, desc: str = "", list_id: str = "") -> ToolResult:
        if not (self.key and self.token):
            return ToolResult.fail("Trello not configured.")
        lid = list_id or self.default_list
        if not lid:
            return ToolResult.fail("need a list_id (or set VESPER_TRELLO_DEFAULT_LIST)")
        try:
            card = self.http.post("/cards",
                                  params={**self._auth(), "idList": lid, "name": name, "desc": desc})
        except HttpError as e:
            return ToolResult.fail(str(e))
        return ToolResult.success(value=card.get("shortUrl"), summary=f"Created card '{name}'.",
                                  url=card.get("shortUrl"), id=card.get("id"))

    def _list_boards(self) -> ToolResult:
        if not (self.key and self.token):
            return ToolResult.fail("Trello not configured.")
        try:
            boards = self.http.get("/members/me/boards", params={**self._auth(), "fields": "name,url"})
        except HttpError as e:
            return ToolResult.fail(str(e))
        items = [{"name": b["name"], "url": b.get("url", "")} for b in boards]
        lines = [f"{b['name']} — {b['url']}" for b in items] or ["(no boards)"]
        return ToolResult.success(value="\n".join(lines), summary=f"{len(items)} boards.",
                                  boards=items)
