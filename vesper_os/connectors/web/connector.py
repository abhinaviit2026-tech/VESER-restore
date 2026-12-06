"""Web connector — search, scrape, and PDF extraction (fully working, keyless).

* ``web.search`` uses the DuckDuckGo HTML endpoint (no API key). If
  ``VESPER_WEB_SERPAPI_KEY`` is set it upgrades to SerpAPI for richer results.
* ``web.scrape`` fetches a URL and returns clean readable text (BeautifulSoup).
* ``web.pdf_extract`` downloads/opens a PDF and returns its text (pypdf).

These tools are marked ``side_effects=False`` so they run for real in dry-run,
which lets the full planner→executor→``${}``-substitution path be exercised
end-to-end without any credentials.
"""

from __future__ import annotations

import io
import re
import urllib.parse

from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) VesperOS/1.0"


class WebConnector(Connector):
    name = "web"

    def on_load(self) -> None:
        import requests  # imported here so discovery stays cheap

        self.requests = requests
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": _UA})
        self.serpapi = self.optional_secret("SERPAPI_KEY")

    def health_check(self):
        return True, ("SerpAPI" if self.serpapi else "keyless (DuckDuckGo)")

    def tools(self):
        return self.bind_tools([
            ToolSpec(
                name="web.search",
                description="Search the web and return the top results (titles, URLs, snippets).",
                params=[ToolParam("query", "string", "search query", required=True),
                        ToolParam("k", "integer", "number of results (default 5)")],
                returns="value=top result URL; data.results=[{title,url,snippet}], data.url, data.text",
                examples=["find the latest AI news", "search for black hole facts",
                          "look up the weather in Mumbai", "what's new in tech"],
                side_effects=False,
                handler=self._search,
            ),
            ToolSpec(
                name="web.scrape",
                description="Fetch a web page and return its readable text content.",
                params=[ToolParam("url", "string", "page URL", required=True),
                        ToolParam("max_chars", "integer", "truncate (default 8000)")],
                returns="value=page text; data.title, data.url",
                examples=["scrape this article", "read that web page", "get the text from this link"],
                side_effects=False,
                handler=self._scrape,
            ),
            ToolSpec(
                name="web.pdf_extract",
                description="Extract text from a PDF given a URL or local path.",
                params=[ToolParam("source", "string", "PDF url or file path", required=True),
                        ToolParam("max_chars", "integer", "truncate (default 12000)")],
                returns="value=pdf text; data.pages",
                examples=["read this pdf", "extract the text from that document"],
                side_effects=False,
                handler=self._pdf_extract,
            ),
        ])

    # ── search ────────────────────────────────────────────────────────────────
    def _search(self, query: str, k: int = 5) -> ToolResult:
        k = int(k or 5)
        try:
            results = self._serpapi_search(query, k) if self.serpapi else self._ddg_search(query, k)
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"search failed: {e}")
        if not results:
            return ToolResult.fail("no results")
        top = results[0]
        lines = [f"{i}. {r['title']} — {r['url']}\n   {r['snippet']}"
                 for i, r in enumerate(results, 1)]
        return ToolResult.success(
            value=top["url"],
            summary=f"Top result: {top['title']}",
            results=results, url=top["url"], title=top["title"],
            text="\n".join(lines),
        )

    def _ddg_search(self, query: str, k: int) -> list[dict]:
        from bs4 import BeautifulSoup

        resp = self.session.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query}, timeout=15,
        )
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        out: list[dict] = []
        for res in soup.select(".result")[: k * 2]:
            a = res.select_one(".result__a")
            if not a:
                continue
            href = a.get("href", "")
            # DDG wraps links: //duckduckgo.com/l/?uddg=<encoded>
            m = re.search(r"uddg=([^&]+)", href)
            url = urllib.parse.unquote(m.group(1)) if m else href
            snippet_el = res.select_one(".result__snippet")
            out.append({
                "title": a.get_text(strip=True),
                "url": url,
                "snippet": snippet_el.get_text(strip=True) if snippet_el else "",
            })
            if len(out) >= k:
                break
        return out

    def _serpapi_search(self, query: str, k: int) -> list[dict]:
        resp = self.session.get(
            "https://serpapi.com/search",
            params={"q": query, "api_key": self.serpapi, "num": k},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        return [
            {"title": r.get("title", ""), "url": r.get("link", ""),
             "snippet": r.get("snippet", "")}
            for r in data.get("organic_results", [])[:k]
        ]

    # ── scrape ────────────────────────────────────────────────────────────────
    def _scrape(self, url: str, max_chars: int = 8000) -> ToolResult:
        from bs4 import BeautifulSoup

        try:
            resp = self.session.get(url, timeout=20)
            resp.raise_for_status()
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"fetch failed: {e}")
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "noscript"]):
            tag.decompose()
        title = soup.title.get_text(strip=True) if soup.title else url
        text = re.sub(r"\n{3,}", "\n\n", soup.get_text("\n", strip=True))[: int(max_chars)]
        return ToolResult.success(value=text, summary=f"Scraped {title} ({len(text)} chars).",
                                  title=title, url=url)

    # ── pdf ───────────────────────────────────────────────────────────────────
    def _pdf_extract(self, source: str, max_chars: int = 12000) -> ToolResult:
        try:
            from pypdf import PdfReader
        except ImportError:
            try:
                from PyPDF2 import PdfReader  # type: ignore
            except ImportError:
                return ToolResult.fail("install pypdf (pip install pypdf) for PDF extraction")
        try:
            if source.lower().startswith(("http://", "https://")):
                data = self.session.get(source, timeout=30).content
                reader = PdfReader(io.BytesIO(data))
            else:
                reader = PdfReader(source)
            pages = [(p.extract_text() or "") for p in reader.pages]
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"pdf extract failed: {e}")
        text = "\n".join(pages)[: int(max_chars)]
        return ToolResult.success(value=text, summary=f"Extracted {len(reader.pages)} pages.",
                                  pages=len(reader.pages))
