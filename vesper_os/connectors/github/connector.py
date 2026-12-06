"""GitHub connector — REST v3 via a personal access token.

Auth: ``VESPER_GITHUB_TOKEN`` (a fine-grained or classic PAT). A default
``owner/repo`` can be set with ``VESPER_GITHUB_DEFAULT_REPO`` so voice commands
like "open an issue titled X" don't need to name the repo every time.
"""

from __future__ import annotations

from vesper_os.connectors._http import HttpClient, HttpError
from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec


class GitHubConnector(Connector):
    name = "github"
    requires_auth = True

    def on_load(self) -> None:
        self._token = self.optional_secret("TOKEN")
        self.default_repo = self.optional_secret("DEFAULT_REPO")
        self.public_http = HttpClient(
            base_url="https://api.github.com",
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        self.http = None
        if self._token:
            self.http = HttpClient(
                base_url="https://api.github.com",
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
            )

    def health_check(self):
        if not self._token:
            return False, "set VESPER_GITHUB_TOKEN (a personal access token)"
        try:
            user = self.http.get("/user")
            return True, f"authenticated as {user.get('login')}"
        except Exception as e:  # noqa: BLE001
            return False, str(e)

    def tools(self):
        return self.bind_tools([
            ToolSpec(name="github.search_repos",
                     description="Search public GitHub repositories.",
                     params=[ToolParam("query", "string", "search text", required=True),
                             ToolParam("k", "integer", "max results")],
                     returns="value=top repo full_name; data.results",
                     examples=["find a github repo for X", "search github for vector databases"],
                     side_effects=False, handler=self._search_repos),
            ToolSpec(name="github.list_issues",
                     description="List open issues in a repository.",
                     params=[ToolParam("repo", "string", "owner/repo (optional if default set)")],
                     returns="value=text list; data.issues",
                     examples=["what issues are open on my repo", "list github issues"],
                     side_effects=False, handler=self._list_issues),
            ToolSpec(name="github.create_issue",
                     description="Open a new issue in a repository.",
                     params=[ToolParam("title", "string", "issue title", required=True),
                             ToolParam("body", "string", "issue body"),
                             ToolParam("repo", "string", "owner/repo (optional if default set)")],
                     returns="value=issue url; data.url, data.number",
                     examples=["open a github issue titled X", "file a bug on my repo"],
                     handler=self._create_issue),
            ToolSpec(name="github.read_file",
                     description="Read a file's contents from a repository.",
                     params=[ToolParam("path", "string", "file path in repo", required=True),
                             ToolParam("repo", "string", "owner/repo (optional)"),
                             ToolParam("ref", "string", "branch/tag/sha")],
                     returns="value=file text; data.url",
                     side_effects=False, handler=self._read_file),
        ])

    # ── helpers ───────────────────────────────────────────────────────────────
    def _repo(self, repo: str = "") -> str:
        r = repo or self.default_repo
        if not r or "/" not in r:
            raise ValueError("need a repo as 'owner/repo' (or set VESPER_GITHUB_DEFAULT_REPO)")
        return r

    def _guard(self) -> ToolResult | None:
        if not self.http:
            return ToolResult.fail("GitHub not configured: set VESPER_GITHUB_TOKEN.")
        return None

    # ── handlers ──────────────────────────────────────────────────────────────
    def _search_repos(self, query: str, k: int = 5) -> ToolResult:
        try:
            client = self.http or self.public_http
            data = client.get("/search/repositories",
                              params={"q": query, "per_page": int(k or 5)})
        except HttpError as e:
            return ToolResult.fail(str(e))
        repos = [{"full_name": r["full_name"], "url": r["html_url"],
                  "stars": r["stargazers_count"], "desc": r.get("description", "")}
                 for r in data.get("items", [])]
        if not repos:
            return ToolResult.fail("no repositories found")
        lines = [f"{r['full_name']} (★{r['stars']}) — {r['desc']}" for r in repos]
        return ToolResult.success(value=repos[0]["full_name"],
                                  summary="\n".join(lines), results=repos,
                                  url=repos[0]["url"])

    def _list_issues(self, repo: str = "") -> ToolResult:
        if (g := self._guard()):
            return g
        try:
            issues = self.http.get(f"/repos/{self._repo(repo)}/issues", params={"state": "open"})
        except (HttpError, ValueError) as e:
            return ToolResult.fail(str(e))
        items = [{"number": i["number"], "title": i["title"], "url": i["html_url"]}
                 for i in issues if "pull_request" not in i]
        lines = [f"#{i['number']} {i['title']}" for i in items] or ["(no open issues)"]
        return ToolResult.success(value="\n".join(lines),
                                  summary=f"{len(items)} open issues.", issues=items)

    def _create_issue(self, title: str, body: str = "", repo: str = "") -> ToolResult:
        if (g := self._guard()):
            return g
        try:
            issue = self.http.post(f"/repos/{self._repo(repo)}/issues",
                                   json={"title": title, "body": body})
        except (HttpError, ValueError) as e:
            return ToolResult.fail(str(e))
        return ToolResult.success(value=issue["html_url"],
                                  summary=f"Opened issue #{issue['number']}.",
                                  url=issue["html_url"], number=issue["number"])

    def _read_file(self, path: str, repo: str = "", ref: str = "") -> ToolResult:
        if (g := self._guard()):
            return g
        import base64

        try:
            params = {"ref": ref} if ref else {}
            data = self.http.get(f"/repos/{self._repo(repo)}/contents/{path}", params=params)
        except (HttpError, ValueError) as e:
            return ToolResult.fail(str(e))
        content = base64.b64decode(data.get("content", "")).decode("utf-8", "replace")
        return ToolResult.success(value=content, summary=f"Read {path}.", url=data.get("html_url"))
