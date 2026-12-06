"""GPT Researcher — deep research worker producing sourced reports.

This connector wraps the ``gpt-researcher`` library as an isolated research
worker.  Given a topic, it autonomously:

1. Plans a research strategy (sub-questions)
2. Crawls the web for relevant sources
3. Synthesizes a detailed, cited report

Two tools are exposed:
* **researcher.research** — full deep research (may take 1-5 minutes)
* **researcher.quick_search** — fast web search + summary (seconds)
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec
from vesper_os.connectors.isolated import isolated_tools

log = logging.getLogger("vesper_os.connectors.researcher")

_GPT_RESEARCHER_AVAILABLE = False
try:
    from gpt_researcher import GPTResearcher  # type: ignore[import-untyped]
    _GPT_RESEARCHER_AVAILABLE = True
except ImportError:
    GPTResearcher = None  # type: ignore[misc,assignment]


def _run_async(coro):
    """Run async coroutine from sync context."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result(timeout=600)
    return asyncio.run(coro)


class ResearcherConnector(Connector):
    name = "researcher"

    def health_check(self):
        if not _GPT_RESEARCHER_AVAILABLE:
            return False, "gpt-researcher not installed (pip install gpt-researcher)"
        has_key = bool(
            os.environ.get("OPENAI_API_KEY")
            or os.environ.get("GEMINI_API_KEY")
            or os.environ.get("TAVILY_API_KEY")
        )
        if not has_key:
            return False, "needs OPENAI_API_KEY or TAVILY_API_KEY in environment"
        return True, "GPT Researcher ready"

    def tools(self):
        return isolated_tools(self.name, self.bind_tools([
            ToolSpec(
                name="researcher.research",
                description="Conduct deep research on a topic. Produces a detailed, "
                            "well-sourced report with citations. May take 1-5 minutes.",
                params=[
                    ToolParam("query", "string",
                              "Research topic or question", required=True),
                    ToolParam("report_type", "string",
                              "Type of report to generate",
                              enum=["research_report", "detailed_report",
                                    "quick_report", "outline_report"],
                              default="research_report"),
                    ToolParam("max_sources", "integer",
                              "Maximum number of web sources to crawl",
                              default=10),
                ],
                returns="value=full research report text; data.sources=list of source URLs",
                examples=[
                    "research the latest developments in quantum computing",
                    "AI ke baare mein detailed report banao",
                    "write a research report on climate change solutions",
                    "LangGraph vs CrewAI comparison research",
                    "gehri research karo blockchain technology pe",
                ],
                handler=self._research,
            ),
            ToolSpec(
                name="researcher.quick_search",
                description="Quick web search and summary on a topic. Fast (seconds, not minutes).",
                params=[
                    ToolParam("query", "string",
                              "What to search for", required=True),
                ],
                returns="value=summary text",
                examples=[
                    "quickly search for latest iPhone price",
                    "jaldi se pata karo aaj ka weather",
                    "quick search about Python 3.13 features",
                ],
                handler=self._quick_search,
            ),
        ]))

    def _research(self, query: str, report_type: str = "research_report",
                  max_sources: int = 10) -> ToolResult:
        if not _GPT_RESEARCHER_AVAILABLE:
            return ToolResult.fail(
                "gpt-researcher not installed. Install: pip install gpt-researcher"
            )
        try:
            async def _do_research():
                researcher = GPTResearcher(
                    query=query,
                    report_type=report_type,
                )
                # Conduct research
                await researcher.conduct_research()
                # Generate report
                report = await researcher.write_report()
                sources = researcher.get_source_urls() if hasattr(researcher, 'get_source_urls') else []
                return report, sources

            report, sources = _run_async(_do_research())
            return ToolResult.success(
                value=report,
                summary=f"Research report on '{query}' ({len(report)} chars, {len(sources)} sources)",
                sources=sources,
                query=query,
            )
        except Exception as e:  # noqa: BLE001
            log.exception("researcher.research failed")
            return ToolResult.fail(f"Research failed: {e}")

    def _quick_search(self, query: str) -> ToolResult:
        if not _GPT_RESEARCHER_AVAILABLE:
            return ToolResult.fail(
                "gpt-researcher not installed. Install: pip install gpt-researcher"
            )
        try:
            async def _do_search():
                researcher = GPTResearcher(
                    query=query,
                    report_type="quick_report",
                )
                await researcher.conduct_research()
                return await researcher.write_report()

            report = _run_async(_do_search())
            return ToolResult.success(
                value=report,
                summary=report[:300] if report else f"Search results for '{query}'",
            )
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"Quick search failed: {e}")
