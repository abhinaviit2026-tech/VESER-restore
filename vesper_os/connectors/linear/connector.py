"""Linear connector — issue tracking via the Linear GraphQL API.

Auth: ``VESPER_LINEAR_API_KEY`` (a personal API key). The connector resolves the
first team automatically when creating an issue if no team ID is given.
"""

from __future__ import annotations

from vesper_os.connectors._http import HttpClient, HttpError
from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec

_ENDPOINT = "https://api.linear.app/graphql"


class LinearConnector(Connector):
    name = "linear"
    requires_auth = True

    def on_load(self) -> None:
        self.api_key = self.optional_secret("API_KEY")
        self._team_id = self.optional_secret("TEAM_ID")
        self.http = HttpClient(headers={"Authorization": self.api_key,
                                        "Content-Type": "application/json"}) if self.api_key else None

    def _gql(self, query: str, variables: dict | None = None):
        return self.http.post(_ENDPOINT, json={"query": query, "variables": variables or {}})

    def health_check(self):
        if not self.api_key:
            return False, "set VESPER_LINEAR_API_KEY"
        try:
            data = self._gql("{ viewer { name } }")
            return True, f"authenticated as {data['data']['viewer']['name']}"
        except Exception as e:  # noqa: BLE001
            return False, str(e)

    def tools(self):
        return self.bind_tools([
            ToolSpec(name="linear.create_issue",
                     description="Create an issue in Linear.",
                     params=[ToolParam("title", "string", "issue title", required=True),
                             ToolParam("description", "string", "issue body"),
                             ToolParam("team_id", "string", "team ID (optional)")],
                     returns="value=issue url; data.url, data.id",
                     examples=["create a linear issue for X", "file a linear ticket",
                               "add a bug in linear"],
                     handler=self._create_issue),
            ToolSpec(name="linear.list_issues",
                     description="List recent issues assigned to you in Linear.",
                     params=[ToolParam("k", "integer", "max results")],
                     returns="value=text list; data.issues",
                     examples=["what are my linear issues", "my linear tickets"],
                     side_effects=False, handler=self._list_issues),
        ])

    def _resolve_team(self) -> str:
        if self._team_id:
            return self._team_id
        data = self._gql("{ teams(first: 1) { nodes { id } } }")
        nodes = data["data"]["teams"]["nodes"]
        if not nodes:
            raise RuntimeError("no Linear teams found")
        self._team_id = nodes[0]["id"]
        return self._team_id

    def _create_issue(self, title: str, description: str = "", team_id: str = "") -> ToolResult:
        if not self.http:
            return ToolResult.fail("Linear not configured.")
        try:
            tid = team_id or self._resolve_team()
            q = """mutation($t:String!,$d:String,$team:String!){
                issueCreate(input:{title:$t,description:$d,teamId:$team}){
                  success issue { id url identifier } } }"""
            data = self._gql(q, {"t": title, "d": description, "team": tid})
            issue = data["data"]["issueCreate"]["issue"]
        except (HttpError, KeyError, RuntimeError) as e:
            return ToolResult.fail(str(e))
        return ToolResult.success(value=issue["url"], summary=f"Created {issue['identifier']}.",
                                  url=issue["url"], id=issue["id"])

    def _list_issues(self, k: int = 10) -> ToolResult:
        if not self.http:
            return ToolResult.fail("Linear not configured.")
        try:
            q = """query($n:Int!){ viewer { assignedIssues(first:$n){
                    nodes { identifier title url } } } }"""
            data = self._gql(q, {"n": int(k or 10)})
            nodes = data["data"]["viewer"]["assignedIssues"]["nodes"]
        except (HttpError, KeyError) as e:
            return ToolResult.fail(str(e))
        items = [{"id": n["identifier"], "title": n["title"], "url": n["url"]} for n in nodes]
        lines = [f"{n['id']} {n['title']}" for n in items] or ["(no issues)"]
        return ToolResult.success(value="\n".join(lines), summary=f"{len(items)} issues.",
                                  issues=items)
