"""Browser automation connector.

``browser.open`` is a dependency-free way to open any URL. ``browser.task``
delegates to the production ``browser-use`` agent when available, falling back
to the monolith's autonomous ``BrowserAgent`` (Playwright/Selenium) through
the bridge.  ``browser.extract`` pulls structured data from a web page.
"""

from __future__ import annotations

import webbrowser

from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec

# Optional: browser-use for production-grade autonomous tasks.
_BROWSER_USE_AVAILABLE = False
try:
    from browser_use import Agent as BrowserUseAgent  # type: ignore[import-untyped]
    _BROWSER_USE_AVAILABLE = True
except ImportError:
    BrowserUseAgent = None  # type: ignore[misc,assignment]


class BrowserConnector(Connector):
    name = "browser"

    def health_check(self):
        if _BROWSER_USE_AVAILABLE:
            return True, "browser-use agent available (production)"
        has_agent = bool(self.bridge and getattr(self.bridge, "_browser_cls", None))
        return True, ("bridge agent available" if has_agent
                      else "open-URL only (no autonomous agent)")

    def tools(self):
        return self.bind_tools([
            ToolSpec(name="browser.open",
                     description="Open a URL in the default web browser.",
                     params=[ToolParam("url", "string", "the URL to open", required=True)],
                     returns="value=opened url; data.url",
                     examples=["open github.com", "go to my dashboard", "open this link"],
                     handler=self._open),
            ToolSpec(name="browser.task",
                     description="Run an autonomous browser task described in natural language "
                                 "(navigate, click, fill forms) using the headless agent.",
                     params=[ToolParam("task", "string", "what to do in the browser", required=True)],
                     returns="value=result text",
                     examples=["search amazon for headphones and open the first result",
                               "fill the signup form on this site",
                               "Amazon pe headphones dhundo"],
                     handler=self._task),
            ToolSpec(name="browser.extract",
                     description="Extract structured data from a web page by describing "
                                 "what to extract in natural language.",
                     params=[
                         ToolParam("url", "string", "URL to extract data from", required=True),
                         ToolParam("instruction", "string",
                                   "What data to extract", required=True),
                     ],
                     returns="value=extracted data as text",
                     examples=["extract product prices from this page",
                               "is page se saare reviews nikaal do"],
                     handler=self._extract),
        ])

    def _open(self, url: str) -> ToolResult:
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        try:
            opened = webbrowser.open(url)
            if opened is False:
                return ToolResult.fail("default browser rejected the URL")
        except Exception as e:  # noqa: BLE001
            return ToolResult.fail(f"could not open browser: {e}")
        return ToolResult.success(value=url, summary=f"Opened {url}.", url=url)

    def _task(self, task: str) -> ToolResult:
        # 1. Try browser-use (production-grade)
        if _BROWSER_USE_AVAILABLE:
            try:
                import asyncio
                import os

                async def _run():
                    llm = self._get_browser_use_llm()
                    agent = BrowserUseAgent(task=task, llm=llm)
                    return await agent.run()

                try:
                    loop = asyncio.get_running_loop()
                except RuntimeError:
                    loop = None

                if loop and loop.is_running():
                    import concurrent.futures
                    with concurrent.futures.ThreadPoolExecutor(1) as pool:
                        out = pool.submit(asyncio.run, _run()).result(timeout=300)
                else:
                    out = asyncio.run(_run())

                return ToolResult.success(value=str(out), summary=str(out)[:200])
            except Exception as e:  # noqa: BLE001
                return ToolResult.fail(f"browser-use task failed: {e}")

        # 2. Fall back to monolith's BrowserAgent
        agent = self.bridge.browser_agent() if self.bridge else None
        if not agent:
            return ToolResult.fail(
                "autonomous browser agent unavailable. Install browser-use: "
                "pip install browser-use"
            )
        for method in ("execute_task", "run_task", "run"):
            fn = getattr(agent, method, None)
            if callable(fn):
                try:
                    out = fn(task)
                except Exception as e:  # noqa: BLE001
                    return ToolResult.fail(f"browser task failed: {e}")
                return ToolResult.success(value=str(out), summary=str(out)[:200])
        return ToolResult.fail("browser agent has no runnable task method")

    def _extract(self, url: str, instruction: str) -> ToolResult:
        if _BROWSER_USE_AVAILABLE:
            try:
                import asyncio
                task = (f"Go to {url}. Extract the following: {instruction}. "
                        f"Return the data as structured text.")

                async def _run():
                    llm = self._get_browser_use_llm()
                    agent = BrowserUseAgent(task=task, llm=llm)
                    return await agent.run()

                try:
                    loop = asyncio.get_running_loop()
                except RuntimeError:
                    loop = None
                if loop and loop.is_running():
                    import concurrent.futures
                    with concurrent.futures.ThreadPoolExecutor(1) as pool:
                        out = pool.submit(asyncio.run, _run()).result(timeout=300)
                else:
                    out = asyncio.run(_run())

                return ToolResult.success(
                    value=str(out),
                    summary=f"Extracted from {url}: {str(out)[:150]}",
                )
            except Exception as e:  # noqa: BLE001
                return ToolResult.fail(f"extraction failed: {e}")
        return ToolResult.fail(
            "browser-use not installed (pip install browser-use). "
            "Needed for data extraction."
        )

    @staticmethod
    def _get_browser_use_llm():
        """Get a LangChain LLM for browser-use from env variables."""
        import os
        try:
            from langchain_google_genai import ChatGoogleGenerativeAI  # type: ignore
            key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
            if key:
                return ChatGoogleGenerativeAI(model="gemini-2.0-flash", google_api_key=key)
        except ImportError:
            pass
        try:
            from langchain_openai import ChatOpenAI  # type: ignore
            if os.environ.get("OPENAI_API_KEY"):
                return ChatOpenAI(model="gpt-4o-mini")
        except ImportError:
            pass
        return None
