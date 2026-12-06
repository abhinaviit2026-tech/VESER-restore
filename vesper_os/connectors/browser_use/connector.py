"""Production-grade browser automation via the ``browser-use`` library.

``browser-use`` is an agentic browser automation framework that uses LLMs to
interpret natural-language tasks and execute them autonomously in a real browser
(Playwright under the hood).  This connector surfaces three tools:

* **browser_use.run_task** — give it a natural-language instruction like
  "go to amazon, search for headphones, add the first one to cart" and it will
  navigate, click, type, and report back.
* **browser_use.extract_data** — structured data extraction from a URL.
* **browser_use.screenshot** — capture a screenshot of a page.

Graceful degradation: if ``browser-use`` is not installed the connector still
loads but every tool returns an informative failure.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec
from vesper_os.connectors.isolated import isolated_tools

log = logging.getLogger("vesper_os.connectors.browser_use")

# Optional import — deferred so manifest discovery doesn't fail.
_BROWSER_USE_AVAILABLE = False
try:
    from browser_use import Agent as BrowserAgent  # type: ignore[import-untyped]
    _BROWSER_USE_AVAILABLE = True
except ImportError:
    BrowserAgent = None  # type: ignore[misc,assignment]


def _run_async(coro):
    """Run an async coroutine from sync code (safe across event-loop states)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result(timeout=300)
    return asyncio.run(coro)


class BrowserUseConnector(Connector):
    name = "browser_use"

    def health_check(self):
        if not _BROWSER_USE_AVAILABLE:
            return False, "browser-use not installed (pip install browser-use)"
        return True, "browser-use agent ready"

    def tools(self):
        return isolated_tools(self.name, self.bind_tools([
            ToolSpec(
                name="browser_use.run_task",
                description="Run an autonomous browser task described in natural language. "
                            "The agent navigates, clicks, fills forms, and reports the result.",
                params=[
                    ToolParam("task", "string",
                              "What to do in the browser (natural language instruction)",
                              required=True),
                    ToolParam("url", "string",
                              "Starting URL (optional — agent can navigate itself)"),
                    ToolParam("headless", "boolean",
                              "Run headless (no visible window)", default=True),
                ],
                returns="value=task result text; data.steps=steps taken",
                examples=[
                    "search amazon for headphones and open the first result",
                    "go to github.com and star the langgraph repo",
                    "fill the contact form on this website",
                    "book a flight from Delhi to Mumbai on MakeMyTrip",
                    "Amazon pe headphones dhundo aur sabse sasta wala cart mein daalo",
                ],
                handler=self._run_task,
            ),
            ToolSpec(
                name="browser_use.extract_data",
                description="Extract structured data from a web page using natural language "
                            "description of what to extract.",
                params=[
                    ToolParam("url", "string", "URL to extract data from", required=True),
                    ToolParam("instruction", "string",
                              "What data to extract (e.g. 'all product prices and names')",
                              required=True),
                ],
                returns="value=extracted data as text",
                examples=[
                    "extract all product names and prices from this page",
                    "get the article title and author from this URL",
                    "is page se saare phone ke naam aur price nikaal do",
                ],
                handler=self._extract_data,
            ),
            ToolSpec(
                name="browser_use.screenshot",
                description="Take a screenshot of a web page.",
                params=[
                    ToolParam("url", "string", "URL to screenshot", required=True),
                ],
                returns="value=screenshot file path",
                examples=[
                    "take a screenshot of google.com",
                    "is website ka screenshot le lo",
                ],
                side_effects=False,
                handler=self._screenshot,
            ),
        ]))

    def _run_task(self, task: str, url: str = "", headless: bool = True) -> ToolResult:
        if not _BROWSER_USE_AVAILABLE:
            return ToolResult.fail(
                "browser-use not installed. Install: pip install browser-use"
            )
        try:
            full_task = task
            if url:
                full_task = f"Go to {url}. Then: {task}"

            async def _execute():
                agent = BrowserAgent(
                    task=full_task,
                    llm=self._get_llm(),
                )
                result = await agent.run()
                return result

            result = _run_async(_execute())
            result_text = str(result) if result else "Task completed."
            return ToolResult.success(
                value=result_text,
                summary=result_text[:200],
            )
        except Exception as e:  # noqa: BLE001
            log.exception("browser_use.run_task failed")
            return ToolResult.fail(f"Browser task failed: {e}")

    def _extract_data(self, url: str, instruction: str) -> ToolResult:
        if not _BROWSER_USE_AVAILABLE:
            return ToolResult.fail(
                "browser-use not installed. Install: pip install browser-use"
            )
        try:
            task = f"Go to {url}. Extract the following: {instruction}. Return the data as structured text."

            async def _execute():
                agent = BrowserAgent(task=task, llm=self._get_llm())
                return await agent.run()

            result = _run_async(_execute())
            result_text = str(result) if result else "No data extracted."
            return ToolResult.success(
                value=result_text,
                summary=f"Extracted data from {url}: {result_text[:150]}",
            )
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"Data extraction failed: {e}")

    def _screenshot(self, url: str) -> ToolResult:
        if not _BROWSER_USE_AVAILABLE:
            return ToolResult.fail(
                "browser-use not installed. Install: pip install browser-use"
            )
        try:
            task = f"Go to {url} and take a screenshot. Save it and report the path."

            async def _execute():
                agent = BrowserAgent(task=task, llm=self._get_llm())
                return await agent.run()

            result = _run_async(_execute())
            return ToolResult.success(
                value=str(result),
                summary=f"Screenshot taken of {url}",
            )
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"Screenshot failed: {e}")

    def _get_llm(self):
        """Get the LLM instance for browser-use agent."""
        from browser_use import ChatGoogle, ChatOpenAI
        key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if key:
            return ChatGoogle(model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"), api_key=key)
        if os.getenv("OPENAI_API_KEY"):
            return ChatOpenAI(model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
        return None
