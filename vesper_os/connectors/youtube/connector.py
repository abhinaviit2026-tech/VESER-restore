"""YouTube connector — search and play.

``youtube.play`` opens the best match in the browser (keyless, via the
``search?...`` + autoplay URL). ``youtube.search`` returns structured results;
with ``VESPER_YOUTUBE_API_KEY`` it uses the Data API, otherwise it scrapes the
results page so it still works without a key.
"""

from __future__ import annotations

import json
import re
import urllib.parse
import webbrowser

from vesper_os.connectors._http import HttpClient, HttpError
from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec


class YouTubeConnector(Connector):
    name = "youtube"

    def on_load(self) -> None:
        self.api_key = self.optional_secret("API_KEY")
        self.http = HttpClient(headers={"User-Agent": "Mozilla/5.0 VesperOS/1.0"})

    def health_check(self):
        return True, ("Data API key set" if self.api_key else "keyless (scrape + browser)")

    def tools(self):
        return self.bind_tools([
            ToolSpec(name="youtube.search",
                     description="Search YouTube and return the top videos.",
                     params=[ToolParam("query", "string", "search text", required=True),
                             ToolParam("k", "integer", "max results")],
                     returns="value=top video url; data.results, data.url",
                     examples=["search youtube for lo-fi beats", "find a video about X"],
                     side_effects=False, handler=self._search),
            ToolSpec(name="youtube.play",
                     description="Play the best-matching video on YouTube in the browser.",
                     params=[ToolParam("query", "string", "what to play", required=True)],
                     returns="value=opened url; data.url",
                     examples=["play despacito", "play some jazz on youtube",
                               "put on relaxing music"],
                     handler=self._play),
        ])

    def _search(self, query: str, k: int = 5) -> ToolResult:
        try:
            results = self._api_search(query, k) if self.api_key else self._scrape_search(query, k)
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"youtube search failed: {e}")
        if not results:
            return ToolResult.fail("no videos found")
        lines = [f"{r['title']} — {r['url']}" for r in results]
        return ToolResult.success(value=results[0]["url"], summary="\n".join(lines),
                                  results=results, url=results[0]["url"])

    def _api_search(self, query: str, k: int) -> list[dict]:
        data = self.http.get(
            "https://www.googleapis.com/youtube/v3/search",
            params={"part": "snippet", "q": query, "maxResults": int(k or 5),
                    "type": "video", "key": self.api_key},
        )
        out = []
        for item in data.get("items", []):
            vid = item["id"]["videoId"]
            out.append({"title": item["snippet"]["title"],
                        "url": f"https://www.youtube.com/watch?v={vid}", "id": vid})
        return out

    def _scrape_search(self, query: str, k: int) -> list[dict]:
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query)
        html = self.http.get(url)
        ids = re.findall(r'"videoId":"([\w-]{11})"', html if isinstance(html, str) else "")
        titles = re.findall(r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*?)"\}', html if isinstance(html, str) else "")
        seen, out = set(), []
        for i, vid in enumerate(ids):
            if vid in seen:
                continue
            seen.add(vid)
            title = titles[i] if i < len(titles) else vid
            out.append({"title": title.encode().decode("unicode_escape", "ignore"),
                        "url": f"https://www.youtube.com/watch?v={vid}", "id": vid})
            if len(out) >= int(k or 5):
                break
        return out

    def _play(self, query: str) -> ToolResult:
        results = []
        try:
            results = self._api_search(query, 1) if self.api_key else self._scrape_search(query, 1)
        except Exception:  # noqa: BLE001
            pass
        if results:
            url = results[0]["url"]
        else:
            # Last-resort: YouTube's "I'm feeling lucky"-style search+autoplay.
            url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query)
        try:
            webbrowser.open(url)
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"could not open browser: {e}")
        return ToolResult.success(value=url, summary=f"Playing '{query}'.", url=url)
