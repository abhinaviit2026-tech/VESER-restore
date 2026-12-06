"""GitLab connector — REST v4 via a personal access token.

Auth: ``VESPER_GITLAB_TOKEN``. For self-managed instances set
``VESPER_GITLAB_BASE_URL`` (default ``https://gitlab.com``).
"""

from __future__ import annotations

import urllib.parse

from vesper_os.connectors._http import HttpClient, HttpError
from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec


class GitLabConnector(Connector):
    name = "gitlab"
    requires_auth = True

    def on_load(self) -> None:
        self.token = self.optional_secret("TOKEN")
        base = self.optional_secret("BASE_URL", "https://gitlab.com")
        self.http = HttpClient(base_url=f"{base.rstrip('/')}/api/v4",
                               headers={"PRIVATE-TOKEN": self.token}) if self.token else None

    def health_check(self):
        if not self.token:
            return False, "set VESPER_GITLAB_TOKEN"
        try:
            user = self.http.get("/user")
            return True, f"authenticated as {user.get('username')}"
        except Exception as e:  # noqa: BLE001
            return False, str(e)

    def tools(self):
        return self.bind_tools([
            ToolSpec(name="gitlab.search_projects",
                     description="Search GitLab projects.",
                     params=[ToolParam("query", "string", "search text", required=True),
                             ToolParam("k", "integer", "max results")],
                     returns="value=top project url; data.results",
                     examples=["find a gitlab project for X", "search gitlab"],
                     side_effects=False, handler=self._search),
            ToolSpec(name="gitlab.create_issue",
                     description="Create an issue in a GitLab project.",
                     params=[ToolParam("project", "string", "project path 'group/name' or ID", required=True),
                             ToolParam("title", "string", "issue title", required=True),
                             ToolParam("description", "string", "issue body")],
                     returns="value=issue url; data.url",
                     examples=["open a gitlab issue", "file a ticket on gitlab"],
                     handler=self._create_issue),
        ])

    def _search(self, query: str, k: int = 5) -> ToolResult:
        if not self.http:
            return ToolResult.fail("GitLab not configured.")
        try:
            data = self.http.get("/projects", params={"search": query, "per_page": int(k or 5)})
        except HttpError as e:
            return ToolResult.fail(str(e))
        items = [{"name": p["path_with_namespace"], "url": p["web_url"]} for p in data]
        if not items:
            return ToolResult.fail("no projects matched")
        lines = [f"{p['name']} — {p['url']}" for p in items]
        return ToolResult.success(value=items[0]["url"], summary="\n".join(lines),
                                  results=items, url=items[0]["url"])

    def _create_issue(self, project: str, title: str, description: str = "") -> ToolResult:
        if not self.http:
            return ToolResult.fail("GitLab not configured.")
        pid = urllib.parse.quote_plus(project) if "/" in project else project
        try:
            issue = self.http.post(f"/projects/{pid}/issues",
                                   params={"title": title, "description": description})
        except HttpError as e:
            return ToolResult.fail(str(e))
        return ToolResult.success(value=issue["web_url"], summary=f"Opened issue #{issue['iid']}.",
                                  url=issue["web_url"])
