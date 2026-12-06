"""Notion connector — REST API via an internal integration secret.

Auth: ``VESPER_NOTION_API_KEY`` (a Notion internal integration token). To create
pages you also need a parent: set ``VESPER_NOTION_PARENT_PAGE`` to a page ID the
integration has been shared with (new pages are created as its children).
"""

from __future__ import annotations

from vesper_os.connectors._http import HttpClient, HttpError
from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec

_VERSION = "2022-06-28"


class NotionConnector(Connector):
    name = "notion"
    requires_auth = True

    def on_load(self) -> None:
        self._token = self.optional_secret("API_KEY")
        self.parent_page = self.optional_secret("PARENT_PAGE")
        self.http = None
        if self._token:
            self.http = HttpClient(
                base_url="https://api.notion.com/v1",
                headers={"Authorization": f"Bearer {self._token}",
                         "Notion-Version": _VERSION,
                         "Content-Type": "application/json"},
            )

    def health_check(self):
        if not self._token:
            return False, "set VESPER_NOTION_API_KEY"
        try:
            me = self.http.get("/users/me")
            return True, f"connected as {me.get('name', me.get('id'))}"
        except Exception as e:  # noqa: BLE001
            return False, str(e)

    def tools(self):
        return self.bind_tools([
            ToolSpec(name="notion.create_page",
                     description="Create a new Notion page with a title and text body.",
                     params=[ToolParam("title", "string", "page title", required=True),
                             ToolParam("content", "string", "body text"),
                             ToolParam("parent", "string", "parent page ID (optional)")],
                     returns="value=page url; data.url, data.id",
                     examples=["make a notion page about X", "create a note in notion",
                               "save this to notion"],
                     handler=self._create_page),
            ToolSpec(name="notion.search",
                     description="Search pages/databases in the Notion workspace.",
                     params=[ToolParam("query", "string", "search text", required=True),
                             ToolParam("k", "integer", "max results")],
                     returns="value=top page url; data.results",
                     examples=["find my notion page about X", "search notion"],
                     side_effects=False, handler=self._search),
            ToolSpec(name="notion.append",
                     description="Append a paragraph of text to an existing Notion page.",
                     params=[ToolParam("page_id", "string", "target page ID", required=True),
                             ToolParam("text", "string", "text to append", required=True)],
                     returns="value=ok", handler=self._append),
        ])

    def _guard(self):
        if not self.http:
            return ToolResult.fail("Notion not configured: set VESPER_NOTION_API_KEY.")
        return None

    @staticmethod
    def _paragraphs(text: str) -> list[dict]:
        blocks = []
        for line in (text or "").split("\n"):
            blocks.append({
                "object": "block", "type": "paragraph",
                "paragraph": {"rich_text": [{"type": "text", "text": {"content": line[:1900]}}]},
            })
        return blocks or [{"object": "block", "type": "paragraph",
                           "paragraph": {"rich_text": []}}]

    # ── handlers ──────────────────────────────────────────────────────────────
    def _create_page(self, title: str, content: str = "", parent: str = "") -> ToolResult:
        if (g := self._guard()):
            return g
        parent_id = parent or self.parent_page
        if not parent_id:
            return ToolResult.fail("set VESPER_NOTION_PARENT_PAGE (a shared page ID) to create pages")
        payload = {
            "parent": {"page_id": parent_id},
            "properties": {"title": {"title": [{"text": {"content": title}}]}},
            "children": self._paragraphs(content),
        }
        try:
            page = self.http.post("/pages", json=payload)
        except HttpError as e:
            return ToolResult.fail(str(e))
        return ToolResult.success(value=page.get("url"), summary=f"Created Notion page '{title}'.",
                                  url=page.get("url"), id=page.get("id"))

    def _search(self, query: str, k: int = 5) -> ToolResult:
        if (g := self._guard()):
            return g
        try:
            data = self.http.post("/search", json={"query": query,
                                                    "page_size": int(k or 5)})
        except HttpError as e:
            return ToolResult.fail(str(e))
        results = []
        for r in data.get("results", []):
            url = r.get("url", "")
            title = _extract_title(r)
            results.append({"title": title, "url": url, "id": r.get("id")})
        if not results:
            return ToolResult.fail("no matches")
        return ToolResult.success(value=results[0]["url"],
                                  summary=f"{len(results)} matches.", results=results,
                                  url=results[0]["url"])

    def _append(self, page_id: str, text: str) -> ToolResult:
        if (g := self._guard()):
            return g
        try:
            self.http.patch(f"/blocks/{page_id}/children",
                            json={"children": self._paragraphs(text)})
        except HttpError as e:
            return ToolResult.fail(str(e))
        return ToolResult.success(value="ok", summary="Appended to the page.")


def _extract_title(obj: dict) -> str:
    props = obj.get("properties", {})
    for prop in props.values():
        if prop.get("type") == "title":
            parts = prop.get("title", [])
            if parts:
                return "".join(p.get("plain_text", "") for p in parts)
    return obj.get("id", "untitled")
