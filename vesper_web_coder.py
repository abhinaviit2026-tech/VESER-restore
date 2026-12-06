#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════════════════╗
║        vesper_web_coder.py  —  Chrome-Powered AI Coding Engine              ║
║        For J.A.R.V.I.S v5.2 — by Abhinav Singh Chauhan, Hedremo Corp       ║
║                                                                              ║
║  HOW IT WORKS:                                                               ║
║  • Opens Chrome with Claude or Gemini (real browser, no API needed)         ║
║  • Types the prompt and WAITS for full code generation                      ║
║  • Detects when AI finishes writing (DOM watching + stable content check)   ║
║  • Copies the generated code via clipboard                                  ║
║  • Saves to file / creates full VS Code project automatically               ║
║  • Learns from every session — saves to ChromaDB memory                     ║
║  • Searches the web for context before prompting AI                         ║
╚══════════════════════════════════════════════════════════════════════════════╝
"""

import os, re, sys, time, json, uuid, shutil, logging, subprocess, threading
import urllib.parse, urllib.request
from pathlib import Path
from datetime import datetime
from typing import Optional

# ── Selenium ──────────────────────────────────────────────────────────────────
try:
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.common.exceptions import (
        TimeoutException, NoSuchElementException,
        StaleElementReferenceException, WebDriverException,
    )
    from webdriver_manager.chrome import ChromeDriverManager
    SELENIUM_OK = True
except ImportError:
    SELENIUM_OK = False

# ── BeautifulSoup for web search parsing ─────────────────────────────────────
try:
    from bs4 import BeautifulSoup
    BS4_OK = True
except ImportError:
    BS4_OK = False

# ── Clipboard ─────────────────────────────────────────────────────────────────
try:
    import pyperclip
    CLIP_OK = True
except ImportError:
    CLIP_OK = False

log = logging.getLogger("vesper.webcoder")


# ═══════════════════════════════════════════════════════════════════════════════
#  CONFIG  (merged with main vesper CONFIG)
# ═══════════════════════════════════════════════════════════════════════════════

WEB_CODER_CONFIG = {
    # Paths
    "CHROME_EXE":          r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "CHROME_PROFILE_DIR":  r"C:\Users\Public\vesperChromeProfile",
    "VSCODE_EXE":          r"code",          # 'code' works if VS Code is in PATH
    "PROJECTS_DIR":        str(Path.home() / "Desktop" / "vesperProjects"),

    # AI URLs
    "CLAUDE_URL":          "https://claude.ai/new",
    "GEMINI_URL":          "https://gemini.google.com/app",

    # Timeouts
    "AI_PAGE_LOAD_TIMEOUT":   30,   # seconds to wait for AI page to load
    "AI_RESPONSE_TIMEOUT":   180,   # max seconds to wait for AI to finish
    "AI_STABLE_WAIT":          4,   # seconds of content stability = done
    "AI_POLL_INTERVAL":      0.8,   # how often to check if AI is done (secs)
    "COPY_RETRY":              3,   # retries for clipboard copy
    "WEB_SEARCH_RESULTS":      3,   # number of search results to use as context

    # Learning
    "LEARN_FROM_AI":          True,   # store AI responses in memory

    # Project templates
    "PROJECT_TEMPLATES": {
        "html":    "html_css_js",
        "react":   "react_vite",
        "python":  "python_script",
        "node":    "node_express",
        "auto":    "html_css_js",
    },
}


# ═══════════════════════════════════════════════════════════════════════════════
#  DOM SELECTORS  for Claude and Gemini
# ═══════════════════════════════════════════════════════════════════════════════

CLAUDE_SELECTORS = {
    # Input box (contenteditable)
    "input": [
        "div[contenteditable='true'][data-placeholder]",
        "div[contenteditable='true'].ProseMirror",
        "div[contenteditable='true']",
        "//div[@contenteditable='true']",
    ],
    # Send button
    "send_btn": [
        "button[aria-label='Send Message']",
        "button[type='button'][aria-label*='Send']",
        "//button[@aria-label='Send Message']",
        "//button[contains(@aria-label,'Send')]",
    ],
    # Response area — where Claude writes code
    "response": [
        "div.font-claude-message",
        "[data-testid='conversation-turn-2']",
        ".claude-message",
        "article",
        "//div[contains(@class,'font-claude-message')]",
    ],
    # Code blocks inside response
    "code_block": [
        "pre code",
        "code",
        ".code-block__code",
        "//pre//code",
    ],
    # Streaming indicator (Claude is typing)
    "streaming": [
        "[data-testid='streaming-indicator']",
        ".streaming",
        "//div[@data-testid='streaming-indicator']",
    ],
    # Stop button (visible while streaming)
    "stop_btn": [
        "button[aria-label='Stop Response']",
        "//button[@aria-label='Stop Response']",
    ],
    # Copy button on code blocks
    "copy_btn": [
        "button[aria-label='Copy code']",
        "//button[@aria-label='Copy code']",
        "//button[contains(@aria-label,'Copy')]",
    ],
}

GEMINI_SELECTORS = {
    "input": [
        "div[contenteditable='true'][aria-label*='message']",
        "rich-textarea div[contenteditable='true']",
        "//div[@contenteditable='true' and contains(@aria-label,'message')]",
        "//rich-textarea//div[@contenteditable='true']",
    ],
    "send_btn": [
        "button[aria-label='Send message']",
        "button.send-button",
        "//button[@aria-label='Send message']",
    ],
    "response": [
        "model-response",
        ".model-response-text",
        "message-content",
        "//model-response",
    ],
    "code_block": [
        "pre code",
        ".code-block",
        "//pre//code",
    ],
    "streaming": [
        ".loading-indicator",
        "//div[contains(@class,'loading')]",
        "[data-is-streaming='true']",
    ],
    "copy_btn": [
        "button[aria-label='Copy code']",
        "//button[contains(@aria-label,'Copy')]",
        "copy-button",
    ],
}


# ═══════════════════════════════════════════════════════════════════════════════
#  WEB SEARCH ENGINE  (DuckDuckGo scrape — no API key needed)
# ═══════════════════════════════════════════════════════════════════════════════

class WebSearchEngine:
    """
    Scrapes DuckDuckGo and Google for context before sending prompts to AI.
    Gives vesper real-world knowledge to write better prompts.
    """

    DDG_URL = "https://html.duckduckgo.com/html/?q="

    def search(self, query: str, n: int = 3) -> str:
        """Return top-n search result snippets as a string."""
        try:
            encoded = urllib.parse.quote(query)
            url = self.DDG_URL + encoded
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120"}
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                html = resp.read().decode("utf-8", errors="replace")

            if BS4_OK:
                soup = BeautifulSoup(html, "html.parser")
                results = []
                for r in soup.select(".result__snippet")[:n]:
                    text = r.get_text(strip=True)
                    if text:
                        results.append(text)
                if results:
                    return f"[Web context for '{query}']\n" + "\n".join(f"• {r}" for r in results)
            return ""
        except Exception as e:
            log.debug(f"WebSearch: {e}")
            return ""

    def search_for_prompt(self, task: str) -> str:
        """
        Given a coding/design task, search for relevant docs/examples
        and return a context string to prepend to the AI prompt.
        """
        # Extract tech keywords
        tech_keywords = []
        tech_map = {
            "react": "React JS best practices 2024",
            "vue": "Vue.js tutorial",
            "tailwind": "Tailwind CSS classes reference",
            "django": "Django project structure",
            "flask": "Flask API example",
            "node": "Node.js Express REST API",
            "three.js": "Three.js scene setup",
            "chart.js": "Chart.js examples",
            "gsap": "GSAP animation examples",
            "shadcn": "shadcn/ui components",
        }
        task_lower = task.lower()
        queries = []
        for kw, q in tech_map.items():
            if kw in task_lower:
                queries.append(q)

        # Always search for the main task
        queries.insert(0, task[:80] + " code example 2024")

        all_context = []
        for q in queries[:2]:  # limit to 2 searches
            ctx = self.search(q, n=2)
            if ctx:
                all_context.append(ctx)

        return "\n\n".join(all_context) if all_context else ""


# ═══════════════════════════════════════════════════════════════════════════════
#  CHROME DRIVER MANAGER
# ═══════════════════════════════════════════════════════════════════════════════

class ChromeDriverPool:
    """
    Manages a persistent Chrome instance for AI interactions.
    Keeps the browser open between requests for speed.
    """

    def __init__(self, cfg: dict):
        self.cfg    = cfg
        self.driver: Optional[webdriver.Chrome] = None
        self._lock  = threading.Lock()

    def get_driver(self) -> Optional[webdriver.Chrome]:
        if self.driver:
            try:
                _ = self.driver.current_url  # ping
                return self.driver
            except Exception:
                self.driver = None

        if not SELENIUM_OK:
            log.error("Selenium not installed. Run: pip install selenium webdriver-manager")
            return None

        try:
            opts = Options()
            opts.add_argument(f"--user-data-dir={self.cfg['CHROME_PROFILE_DIR']}")
            opts.add_argument("--no-sandbox")
            opts.add_argument("--disable-dev-shm-usage")
            opts.add_argument("--disable-blink-features=AutomationControlled")
            opts.add_argument("--start-maximized")
            opts.add_experimental_option("excludeSwitches", ["enable-automation"])
            opts.add_experimental_option("useAutomationExtension", False)
            # Disable notifications
            opts.add_experimental_option("prefs", {
                "profile.default_content_setting_values.notifications": 2
            })

            svc = Service(ChromeDriverManager().install())
            self.driver = webdriver.Chrome(service=svc, options=opts)

            # Hide webdriver fingerprint
            self.driver.execute_cdp_cmd(
                "Page.addScriptToEvaluateOnNewDocument",
                {"source": "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})"}
            )
            log.info("Chrome driver started ✓")
            return self.driver
        except Exception as e:
            log.error(f"Chrome driver init: {e}")
            return None

    def quit(self):
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None


# ═══════════════════════════════════════════════════════════════════════════════
#  AI RESPONSE WAITER
#  Watches DOM until AI stops generating, then extracts code
# ═══════════════════════════════════════════════════════════════════════════════

class AIResponseWaiter:
    """
    Polls the page until the AI finishes generating,
    using content-stability detection (text stops changing).
    """

    def __init__(self, driver: webdriver.Chrome, cfg: dict, ai: str = "claude"):
        self.driver  = driver
        self.cfg     = cfg
        self.ai      = ai.lower()
        self.sels    = CLAUDE_SELECTORS if "claude" in ai.lower() else GEMINI_SELECTORS

    def wait_for_response(self) -> str:
        """
        Wait for the AI to finish streaming, then return the full response text.
        Strategy:
          1. Wait for any response to appear
          2. Poll content every AI_POLL_INTERVAL seconds
          3. If content hasn't changed for AI_STABLE_WAIT seconds → done
        """
        timeout   = self.cfg["AI_RESPONSE_TIMEOUT"]
        stable    = self.cfg["AI_STABLE_WAIT"]
        poll      = self.cfg["AI_POLL_INTERVAL"]
        deadline  = time.time() + timeout

        log.info(f"[AIWaiter] Waiting for {self.ai} to respond (max {timeout}s)…")

        # Phase 1: Wait for ANY response to appear
        time.sleep(2.0)

        # Phase 2: Poll until stable
        last_text     = ""
        stable_since  = None

        while time.time() < deadline:
            current_text = self._get_response_text()

            if current_text != last_text:
                last_text    = current_text
                stable_since = None
            else:
                if stable_since is None:
                    stable_since = time.time()
                elif time.time() - stable_since >= stable:
                    # Check we actually have content
                    if len(current_text.strip()) > 20:
                        log.info(f"[AIWaiter] Response stable. Length: {len(current_text)}")
                        return current_text

            # Check if streaming indicator is gone
            if not self._is_streaming():
                time.sleep(1.5)  # extra settle time
                final = self._get_response_text()
                if len(final.strip()) > 20:
                    log.info(f"[AIWaiter] Stream ended. Length: {len(final)}")
                    return final

            time.sleep(poll)

        log.warning("[AIWaiter] Timeout — returning whatever we have")
        return self._get_response_text()

    def _get_response_text(self) -> str:
        """Extract all text from the latest AI response."""
        for sel in self.sels["response"]:
            try:
                if sel.startswith("//"):
                    els = self.driver.find_elements(By.XPATH, sel)
                else:
                    els = self.driver.find_elements(By.CSS_SELECTOR, sel)
                if els:
                    # Get the LAST response element (latest reply)
                    return els[-1].text.strip()
            except Exception:
                continue
        # Fallback: just grab body text after the prompt area
        try:
            return self.driver.find_element(By.TAG_NAME, "body").text[-3000:]
        except Exception:
            return ""

    def _is_streaming(self) -> bool:
        """Check if the AI is still generating."""
        for sel in self.sels.get("streaming", []):
            try:
                if sel.startswith("//"):
                    els = self.driver.find_elements(By.XPATH, sel)
                else:
                    els = self.driver.find_elements(By.CSS_SELECTOR, sel)
                if els and any(e.is_displayed() for e in els):
                    return True
            except Exception:
                continue

        # Also check for stop button (Claude shows it while streaming)
        for sel in self.sels.get("stop_btn", []):
            try:
                if sel.startswith("//"):
                    els = self.driver.find_elements(By.XPATH, sel)
                else:
                    els = self.driver.find_elements(By.CSS_SELECTOR, sel)
                if els and any(e.is_displayed() for e in els):
                    return True
            except Exception:
                continue
        return False

    def extract_code_blocks(self) -> list[dict]:
        """
        Extract all code blocks from the AI response.
        Returns list of {language, code} dicts.
        """
        blocks = []
        for sel in self.sels["code_block"]:
            try:
                if sel.startswith("//"):
                    els = self.driver.find_elements(By.XPATH, sel)
                else:
                    els = self.driver.find_elements(By.CSS_SELECTOR, sel)
                for el in els:
                    code = el.text.strip()
                    lang = el.get_attribute("class") or ""
                    # Extract language from class like "language-python"
                    lang_match = re.search(r"language-(\w+)", lang)
                    language = lang_match.group(1) if lang_match else "txt"
                    if code and len(code) > 10:
                        blocks.append({"language": language, "code": code})
                if blocks:
                    break
            except Exception:
                continue
        return blocks

    def click_copy_button(self) -> bool:
        """Try clicking the copy button on the first code block."""
        for sel in self.sels.get("copy_btn", []):
            try:
                if sel.startswith("//"):
                    btns = self.driver.find_elements(By.XPATH, sel)
                else:
                    btns = self.driver.find_elements(By.CSS_SELECTOR, sel)
                for btn in btns:
                    if btn.is_displayed():
                        self.driver.execute_script("arguments[0].click();", btn)
                        time.sleep(0.5)
                        log.info("[AIWaiter] Clicked copy button ✓")
                        return True
            except Exception:
                continue
        return False


# ═══════════════════════════════════════════════════════════════════════════════
#  CLIPBOARD MANAGER
# ═══════════════════════════════════════════════════════════════════════════════

class ClipboardManager:

    @staticmethod
    def copy(text: str) -> bool:
        """Copy text to Windows clipboard."""
        # Method 1: pyperclip
        if CLIP_OK:
            try:
                pyperclip.copy(text)
                return True
            except Exception:
                pass

        # Method 2: clip command (Windows)
        try:
            proc = subprocess.Popen(
                ["clip"],
                stdin=subprocess.PIPE,
                close_fds=True
            )
            proc.communicate(input=text.encode("utf-16"))
            return True
        except Exception:
            pass

        # Method 3: PowerShell
        try:
            ps_cmd = f'Set-Clipboard -Value @\'\n{text}\n\'@'
            subprocess.run(
                ["powershell", "-command", ps_cmd],
                capture_output=True,
                timeout=5
            )
            return True
        except Exception:
            pass

        return False

    @staticmethod
    def get() -> str:
        """Get text from clipboard."""
        if CLIP_OK:
            try:
                return pyperclip.paste()
            except Exception:
                pass
        try:
            result = subprocess.run(
                ["powershell", "-command", "Get-Clipboard"],
                capture_output=True,
                text=True,
                timeout=5
            )
            return result.stdout.strip()
        except Exception:
            return ""

    @staticmethod
    def get_from_driver(driver: webdriver.Chrome) -> str:
        """Extract clipboard content via JavaScript in browser context."""
        try:
            # This works if the page has clipboard write permission
            result = driver.execute_script(
                "return await navigator.clipboard.readText().catch(()=>'')"
            )
            return result or ""
        except Exception:
            return ""


# ═══════════════════════════════════════════════════════════════════════════════
#  VS CODE PROJECT CREATOR
# ═══════════════════════════════════════════════════════════════════════════════

class VSCodeProjectCreator:
    """
    Creates a full VS Code project structure for the generated code,
    then opens it in VS Code automatically.
    """

    VSCODE_SETTINGS = {
        "editor.fontSize": 14,
        "editor.tabSize": 2,
        "editor.formatOnSave": True,
        "editor.wordWrap": "on",
        "files.autoSave": "afterDelay",
        "files.autoSaveDelay": 1000,
        "terminal.integrated.defaultProfile.windows": "PowerShell",
    }

    def __init__(self, cfg: dict):
        self.cfg      = cfg
        self.base_dir = Path(cfg["PROJECTS_DIR"])
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def create_project(
        self,
        task_name: str,
        code_blocks: list[dict],
        full_response: str,
        tech: str = "html"
    ) -> dict:
        """
        Create a full project directory with:
        - Generated code files
        - README.md with full AI response
        - .vscode/settings.json
        - package.json / requirements.txt (if applicable)
        - Open in VS Code
        Returns: {project_dir, main_file, all_files}
        """
        # Sanitize project name
        slug = re.sub(r"[^\w\s-]", "", task_name[:40]).strip().lower()
        slug = re.sub(r"[\s]+", "_", slug)
        ts   = datetime.now().strftime("%Y%m%d_%H%M")
        proj_name = f"vesper_{slug}_{ts}"
        proj_dir  = self.base_dir / proj_name
        proj_dir.mkdir(parents=True, exist_ok=True)

        # Create .vscode/settings.json
        vscode_dir = proj_dir / ".vscode"
        vscode_dir.mkdir(exist_ok=True)
        (vscode_dir / "settings.json").write_text(
            json.dumps(self.VSCODE_SETTINGS, indent=2),
            encoding="utf-8"
        )

        all_files = []
        main_file = None

        # Write code blocks to files
        if code_blocks:
            for i, block in enumerate(code_blocks):
                lang     = block.get("language", "txt").lower()
                code     = block["code"]
                filename = self._filename_for_lang(lang, i, tech)
                fpath    = proj_dir / filename
                fpath.write_text(code, encoding="utf-8")
                all_files.append(str(fpath))
                if i == 0:
                    main_file = str(fpath)
                log.info(f"[VSCode] Wrote: {filename} ({len(code)} chars)")
        else:
            # No code blocks — save full response as markdown
            fpath = proj_dir / "response.md"
            fpath.write_text(full_response, encoding="utf-8")
            all_files.append(str(fpath))
            main_file = str(fpath)

        # README.md
        readme = self._make_readme(task_name, proj_name, code_blocks, tech)
        (proj_dir / "README.md").write_text(readme, encoding="utf-8")
        all_files.append(str(proj_dir / "README.md"))

        # Tech-specific extras
        self._add_extras(proj_dir, tech, code_blocks)

        # Open in VS Code
        opened = self._open_vscode(proj_dir, main_file)

        return {
            "project_dir": str(proj_dir),
            "main_file":   main_file,
            "all_files":   all_files,
            "opened_vscode": opened,
            "project_name": proj_name,
        }

    def _filename_for_lang(self, lang: str, idx: int, tech: str) -> str:
        ext_map = {
            "html":       "index.html",
            "css":        "style.css",
            "javascript": "script.js",
            "js":         "script.js",
            "typescript": "index.ts",
            "ts":         "index.ts",
            "python":     "main.py",
            "py":         "main.py",
            "jsx":        "App.jsx",
            "tsx":        "App.tsx",
            "json":       "config.json",
            "bash":       "setup.sh",
            "sh":         "setup.sh",
            "sql":        "schema.sql",
            "scss":       "style.scss",
            "markdown":   "README.md",
            "md":         "README.md",
        }
        if idx == 0:
            return ext_map.get(lang, f"main_{idx}.{lang}")
        else:
            # suffix for extras
            base, ext = ext_map.get(lang, f"file_{idx}.{lang}").rsplit(".", 1)
            return f"{base}_{idx}.{ext}"

    def _make_readme(
        self,
        task: str,
        proj_name: str,
        code_blocks: list[dict],
        tech: str
    ) -> str:
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        files_list = "\n".join(
            f"- `{self._filename_for_lang(b.get('language','txt'), i, tech)}`"
            for i, b in enumerate(code_blocks)
        ) or "- `response.md`"
        return f"""# {task}

> Generated by J.A.R.V.I.S (vesper) for Abhinav Singh Chauhan  
> Hedremo Corporation | {now}

## Project: `{proj_name}`
## Tech: `{tech.upper()}`

## Files
{files_list}
- `README.md` — this file
- `.vscode/settings.json` — VS Code config

## How to run
{'Open `index.html` in Chrome.' if tech in ('html','auto') else ''}
{'Run `npm install && npm run dev`' if tech == 'react' else ''}
{'Run `python main.py`' if tech == 'python' else ''}
"""

    def _add_extras(self, proj_dir: Path, tech: str, code_blocks: list[dict]):
        """Add package.json, requirements.txt, etc."""
        langs = [b.get("language", "") for b in code_blocks]

        if tech == "react" or "jsx" in langs or "tsx" in langs:
            pkg = {
                "name": proj_dir.name.lower().replace(" ", "-"),
                "version": "1.0.0",
                "private": True,
                "scripts": {
                    "dev": "vite",
                    "build": "vite build",
                    "preview": "vite preview"
                },
                "dependencies": {"react": "^18.2.0", "react-dom": "^18.2.0"},
                "devDependencies": {"vite": "^5.0.0", "@vitejs/plugin-react": "^4.0.0"}
            }
            (proj_dir / "package.json").write_text(json.dumps(pkg, indent=2), encoding="utf-8")

        if "python" in langs or "py" in langs:
            (proj_dir / "requirements.txt").write_text(
                "# Add your dependencies here\n# pip install -r requirements.txt\n",
                encoding="utf-8"
            )

        # .gitignore
        (proj_dir / ".gitignore").write_text(
            "node_modules/\n__pycache__/\n.env\ndist/\n.DS_Store\n",
            encoding="utf-8"
        )

    def _open_vscode(self, proj_dir: Path, main_file: Optional[str]) -> bool:
        """Open the project folder in VS Code."""
        try:
            subprocess.Popen([self.cfg["VSCODE_EXE"], str(proj_dir)])
            time.sleep(1.5)
            # Also open the main file
            if main_file:
                subprocess.Popen([self.cfg["VSCODE_EXE"], main_file])
            log.info(f"[VSCode] Opened: {proj_dir}")
            return True
        except FileNotFoundError:
            log.warning("VS Code not found. Try: code . from terminal.")
            return False
        except Exception as e:
            log.warning(f"VS Code open: {e}")
            return False


# ═══════════════════════════════════════════════════════════════════════════════
#  AI PROMPT BUILDER
#  Crafts smart prompts using web search context + task analysis
# ═══════════════════════════════════════════════════════════════════════════════

class AIPromptBuilder:
    """
    Builds rich prompts for Claude or Gemini based on:
    - The user's task description
    - Web search context
    - Detected tech stack
    - Hedremo/Abhinav branding if relevant
    """

    CLAUDE_SYSTEM = (
        "You are an elite full-stack developer for Abhinav Singh Chauhan, "
        "Chairman of Hedremo Corporation. Build EXACTLY what is requested. "
        "Code must be: production-ready, complete, no placeholders. "
        "Modern design: glassmorphism, dark themes, vibrant accents, smooth animations. "
        "Output ONLY the complete code. No explanation before. Just the code."
    )

    GEMINI_SYSTEM = (
        "You are an expert developer. Build exactly what is requested. "
        "Complete, production-ready code only. Modern, beautiful design. "
        "Dark themes with vibrant colors by default. No placeholder code."
    )

    def build(
        self,
        task: str,
        tech: str = "auto",
        web_context: str = "",
        extra_requirements: str = "",
        ai: str = "claude"
    ) -> str:
        """Build the full prompt string."""

        system = self.CLAUDE_SYSTEM if "claude" in ai.lower() else self.GEMINI_SYSTEM

        # Detect tech
        tech_hint = self._tech_hint(task, tech)

        # Build prompt
        parts = [system, ""]

        if web_context:
            parts.append(f"REFERENCE CONTEXT (from web):\n{web_context}\n")

        parts.append(f"BUILD REQUEST:\n{task}")
        parts.append(f"\nTECHNOLOGY: {tech_hint}")

        if extra_requirements:
            parts.append(f"\nADDITIONAL REQUIREMENTS:\n{extra_requirements}")

        parts.append("\nDESIGN REQUIREMENTS:")
        parts.append("- Dark theme with vibrant accent colors (purple/cyan/orange gradient preferred)")
        parts.append("- Glassmorphism cards with backdrop-filter blur")
        parts.append("- Smooth CSS animations and transitions")
        parts.append("- Google Fonts via CDN")
        parts.append("- Font Awesome icons via CDN")
        parts.append("- Fully responsive (mobile-first)")
        parts.append("- Production-ready, complete, zero placeholders")

        if tech in ("html", "auto") or "html" in task.lower():
            parts.append("- Single self-contained HTML file (inline CSS + JS)")

        if "react" in tech or "react" in task.lower():
            parts.append("- Single HTML file loading React 18 + ReactDOM + Babel from CDN")
            parts.append("- All JSX inside <script type='text/babel'>")

        parts.append(f"\nOwner: Abhinav Singh Chauhan, Hedremo Corporation")
        parts.append("Output ONLY the complete code. Start immediately with the code.")

        return "\n".join(parts)

    def _tech_hint(self, task: str, tech: str) -> str:
        task_lower = task.lower()
        if tech != "auto":
            return tech.upper()
        if "react" in task_lower:
            return "React (CDN, single HTML file)"
        if any(k in task_lower for k in ["python", "script", "automation", "bot"]):
            return "Python"
        if any(k in task_lower for k in ["node", "express", "api", "backend"]):
            return "Node.js"
        return "HTML/CSS/JavaScript (single file, self-contained)"


# ═══════════════════════════════════════════════════════════════════════════════
#  AI PAGE INTERACTOR
#  Navigates Claude/Gemini, types prompt, waits for response
# ═══════════════════════════════════════════════════════════════════════════════

class AIPageInteractor:
    """
    Core engine: opens Claude or Gemini in Chrome,
    sends a prompt, waits for the full response, extracts code.
    """

    def __init__(self, driver: webdriver.Chrome, cfg: dict, tts=None):
        self.driver = driver
        self.cfg    = cfg
        self.tts    = tts

    def _say(self, msg: str):
        print(f"  🤖 vesper: {msg}")
        if self.tts:
            self.tts.speak(msg)

    def open_ai(self, ai: str = "claude") -> bool:
        """Navigate to Claude or Gemini new chat page."""
        url_map = {
            "claude":  self.cfg["CLAUDE_URL"],
            "gemini":  self.cfg["GEMINI_URL"],
        }
        url = url_map.get(ai.lower(), self.cfg["CLAUDE_URL"])

        try:
            self._say(f"Opening {ai.capitalize()} in Chrome…")
            self.driver.get(url)
            WebDriverWait(self.driver, self.cfg["AI_PAGE_LOAD_TIMEOUT"]).until(
                EC.presence_of_element_located((By.TAG_NAME, "body"))
            )
            time.sleep(3)  # let JS fully load
            log.info(f"[AIPage] {ai} loaded: {self.driver.current_url}")
            return True
        except Exception as e:
            log.error(f"[AIPage] Open {ai}: {e}")
            return False

    def type_prompt(self, prompt: str, ai: str = "claude") -> bool:
        """Type the prompt into the AI input box and send it."""
        sels = CLAUDE_SELECTORS if "claude" in ai.lower() else GEMINI_SELECTORS

        # Find input box
        input_el = None
        for sel in sels["input"]:
            try:
                if sel.startswith("//"):
                    input_el = WebDriverWait(self.driver, 10).until(
                        EC.element_to_be_clickable((By.XPATH, sel))
                    )
                else:
                    input_el = WebDriverWait(self.driver, 10).until(
                        EC.element_to_be_clickable((By.CSS_SELECTOR, sel))
                    )
                if input_el:
                    break
            except Exception:
                continue

        if not input_el:
            log.error("[AIPage] Could not find input box")
            return False

        # Click and focus
        try:
            self.driver.execute_script("arguments[0].click();", input_el)
            time.sleep(0.3)
            input_el.click()
            time.sleep(0.3)
        except Exception:
            pass

        # Clear existing content
        try:
            input_el.send_keys(Keys.CONTROL + "a")
            time.sleep(0.1)
            input_el.send_keys(Keys.DELETE)
            time.sleep(0.2)
        except Exception:
            pass

        # Copy prompt to clipboard and paste (faster + handles special chars)
        ClipboardManager.copy(prompt)
        time.sleep(0.3)
        try:
            input_el.send_keys(Keys.CONTROL + "v")
            time.sleep(0.5)
        except Exception:
            # Fallback: type character by character (slow but reliable)
            self.driver.execute_script(
                "arguments[0].textContent = arguments[1];", input_el, prompt
            )

        # Send
        time.sleep(0.5)
        sent = False

        # Try send button first
        for sel in sels["send_btn"]:
            try:
                if sel.startswith("//"):
                    btn = self.driver.find_element(By.XPATH, sel)
                else:
                    btn = self.driver.find_element(By.CSS_SELECTOR, sel)
                if btn and btn.is_displayed():
                    self.driver.execute_script("arguments[0].click();", btn)
                    sent = True
                    break
            except Exception:
                continue

        if not sent:
            # Fallback: Enter key
            try:
                input_el.send_keys(Keys.RETURN)
                sent = True
            except Exception:
                pass

        if sent:
            log.info(f"[AIPage] Prompt sent to {ai} ({len(prompt)} chars)")
            self._say(f"Prompt sent to {ai.capitalize()}. Waiting for response…")
        return sent

    def get_response(self, ai: str = "claude") -> tuple[str, list[dict]]:
        """
        Wait for full AI response and extract code blocks.
        Returns: (full_response_text, code_blocks)
        """
        waiter = AIResponseWaiter(self.driver, self.cfg, ai)
        full_text = waiter.wait_for_response()
        code_blocks = waiter.extract_code_blocks()

        # Also try to get code via copy button
        if not code_blocks:
            if waiter.click_copy_button():
                time.sleep(0.5)
                pasted = ClipboardManager.get()
                if pasted and len(pasted) > 20:
                    code_blocks = [{"language": "html", "code": pasted}]

        log.info(f"[AIPage] Got response: {len(full_text)} chars, {len(code_blocks)} code blocks")
        return full_text, code_blocks


# ═══════════════════════════════════════════════════════════════════════════════
#  LEARNING ENGINE
#  Stores AI interactions in ChromaDB for future reference
# ═══════════════════════════════════════════════════════════════════════════════

class AILearningEngine:
    """
    After every Claude/Gemini interaction, extract key patterns,
    techniques, and code snippets and store them in ChromaDB memory.
    """

    def __init__(self, memory=None, gemini_engine=None):
        self.memory = memory
        self.gemini = gemini_engine

    def learn_from_interaction(
        self,
        task: str,
        ai_used: str,
        full_response: str,
        code_blocks: list[dict],
        web_context: str = ""
    ):
        """Extract and store learnings from an AI coding session."""
        if not self.memory or not self.memory._ready:
            return

        threading.Thread(
            target=self._learn_bg,
            args=(task, ai_used, full_response, code_blocks, web_context),
            daemon=True
        ).start()

    def _learn_bg(self, task, ai_used, full_response, code_blocks, web_context):
        try:
            # 1. Store the task + AI combo as a pattern
            for block in code_blocks[:2]:  # store first 2 code blocks
                chunk = (
                    f"[TASK: {task}] [AI: {ai_used.upper()}]\n"
                    f"[LANGUAGE: {block.get('language','?')}]\n"
                    f"CODE:\n{block['code'][:800]}"
                )
                self.memory.col_kb.add(
                    documents=[chunk],
                    ids=[f"ai_learn_{uuid.uuid4().hex[:10]}"],
                    metadatas=[{
                        "source":   f"ai_learning_{ai_used}",
                        "task":     task[:100],
                        "ai":       ai_used,
                        "language": block.get("language", "unknown"),
                        "ts":       datetime.now().isoformat(),
                        "type":     "ai_generated_code",
                    }]
                )

            # 2. Store summarized learnings using Gemini
            if self.gemini and self.gemini._ready and len(full_response) > 100:
                summary_prompt = (
                    f"Extract 3-5 key coding patterns, techniques, or insights from this "
                    f"AI-generated response for future reference. Be concise.\n\n"
                    f"TASK: {task}\nRESPONSE (excerpt):\n{full_response[:1500]}"
                )
                summary = self.gemini.quick_answer(summary_prompt)
                if summary:
                    self.memory.col_kb.add(
                        documents=[f"[LEARNING from {ai_used}] {summary}"],
                        ids=[f"ai_insight_{uuid.uuid4().hex[:10]}"],
                        metadatas=[{
                            "source": "ai_insight",
                            "task":   task[:100],
                            "ai":     ai_used,
                            "ts":     datetime.now().isoformat(),
                            "type":   "ai_insight",
                        }]
                    )

            # 3. Store web context that proved useful
            if web_context:
                self.memory.col_kb.add(
                    documents=[f"[WEB CONTEXT for '{task}']\n{web_context[:600]}"],
                    ids=[f"web_ctx_{uuid.uuid4().hex[:10]}"],
                    metadatas=[{
                        "source": "web_search_context",
                        "task":   task[:100],
                        "ts":     datetime.now().isoformat(),
                        "type":   "web_context",
                    }]
                )

            log.info(f"[Learning] Stored {len(code_blocks)} code blocks + insights from {ai_used} ✓")
        except Exception as e:
            log.warning(f"[Learning] Store failed: {e}")


# ═══════════════════════════════════════════════════════════════════════════════
#  MAIN: WEB CODER ENGINE
#  Top-level class — this is what vesper calls
# ═══════════════════════════════════════════════════════════════════════════════

class WebCoderEngine:
    """
    The main engine that orchestrates:
    1. Web search for context
    2. Open Claude or Gemini in Chrome
    3. Send smart prompt, wait for full code generation
    4. Extract and save code
    5. Create VS Code project
    6. Learn from the interaction

    This is designed as a drop-in replacement/enhancement
    for the WebAppBuilder class in vesper v5.1.
    """

    def __init__(self, tts=None, memory=None, gemini_engine=None, cfg: dict = None):
        self.tts      = tts
        self.memory   = memory
        self.gemini   = gemini_engine
        self.cfg      = {**WEB_CODER_CONFIG, **(cfg or {})}

        self.chrome   = ChromeDriverPool(self.cfg)
        self.searcher = WebSearchEngine()
        self.prompter = AIPromptBuilder()
        self.vscode   = VSCodeProjectCreator(self.cfg)
        self.learner  = AILearningEngine(memory, gemini_engine)
        self._lock    = threading.Lock()

        log.info("WebCoderEngine ✓ (Chrome + Claude/Gemini + VS Code + Learning)")

    def _say(self, msg: str):
        print(f"  🤖 vesper: {msg}")
        if self.tts:
            self.tts.speak(msg)

    # ── Main build method ─────────────────────────────────────────────────────

    def build(
        self,
        task: str,
        tech: str = "auto",
        ai: str = "claude",           # "claude" or "gemini"
        output_path: str = None,      # specific file path (optional)
        use_both_ais: bool = False,   # use Claude first, then refine with Gemini
    ) -> str:
        """
        Full pipeline: search → prompt → AI → extract → save → open VS Code.
        """
        with self._lock:
            return self._build_impl(task, tech, ai, output_path, use_both_ais)

    def _build_impl(self, task, tech, ai, output_path, use_both_ais) -> str:
        self._say(f"Starting build: '{task[:50]}' using {ai.upper()}…")

        # Step 1: Web search for context
        self._say("Searching the web for reference context…")
        web_context = self.searcher.search_for_prompt(task)
        if web_context:
            log.info(f"[WebCoder] Got web context: {len(web_context)} chars")

        # Step 2: Build smart prompt
        prompt = self.prompter.build(
            task=task,
            tech=tech,
            web_context=web_context,
            ai=ai
        )

        # Step 3: Get Chrome driver
        driver = self.chrome.get_driver()
        if not driver:
            return "Chrome driver unavailable. Please install: pip install selenium webdriver-manager"

        interactor = AIPageInteractor(driver, self.cfg, self.tts)

        # Step 4: Open AI + send prompt
        if not interactor.open_ai(ai):
            return f"Could not open {ai.capitalize()} in Chrome, Sir. Check your internet connection."

        if not interactor.type_prompt(prompt, ai):
            return f"Could not type prompt into {ai.capitalize()}, Sir."

        # Step 5: Wait for full response
        self._say(f"{ai.capitalize()} is writing code… This may take a minute.")
        full_response, code_blocks = interactor.get_response(ai)

        if not full_response:
            return f"{ai.capitalize()} didn't respond, Sir. Try again."

        self._say(f"Got {len(code_blocks)} code block(s). Saving project…")

        # Step 6: Handle output
        if output_path:
            # Save to specific file
            result = self._save_to_path(output_path, code_blocks, full_response)
        else:
            # Create VS Code project
            result_info = self.vscode.create_project(
                task_name=task,
                code_blocks=code_blocks,
                full_response=full_response,
                tech=tech
            )
            result = self._format_result(result_info, task, ai, code_blocks)

        # Step 7: Use both AIs (optional — refine with Gemini after Claude)
        if use_both_ais and ai == "claude" and code_blocks:
            threading.Thread(
                target=self._refine_with_gemini,
                args=(task, code_blocks, tech),
                daemon=True
            ).start()

        # Step 8: Learn from interaction
        if self.cfg.get("LEARN_FROM_AI", True):
            self.learner.learn_from_interaction(
                task=task,
                ai_used=ai,
                full_response=full_response,
                code_blocks=code_blocks,
                web_context=web_context
            )

        return result

    def _save_to_path(self, path: str, code_blocks: list[dict], full_response: str) -> str:
        """Save generated code to a specific file path."""
        try:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)

            if code_blocks:
                content = code_blocks[0]["code"]
            else:
                # Try to extract code from response
                content = self._extract_code_from_text(full_response)

            p.write_text(content, encoding="utf-8")

            # Open in VS Code
            try:
                subprocess.Popen(["code", str(p)])
            except Exception:
                pass

            # Also open in browser if HTML
            if p.suffix in (".html", ".htm"):
                try:
                    import webbrowser
                    webbrowser.open(f"file:///{p}")
                except Exception:
                    pass

            return (
                f"Code saved to '{p.name}', Sir. "
                f"VS Code opened. "
                f"({len(content)} characters written)"
            )
        except Exception as e:
            return f"Save failed: {e}"

    def _extract_code_from_text(self, text: str) -> str:
        """Extract code from markdown fences in text."""
        patterns = [
            r"```(?:\w+)?\n([\s\S]*?)```",
            r"```([\s\S]*?)```",
        ]
        for p in patterns:
            matches = re.findall(p, text)
            if matches:
                return "\n\n".join(matches)
        return text  # return as-is

    def _format_result(
        self,
        result_info: dict,
        task: str,
        ai: str,
        code_blocks: list[dict]
    ) -> str:
        proj = result_info.get("project_name", "unknown")
        n    = len(code_blocks)
        opened = result_info.get("opened_vscode", False)

        msg = (
            f"Project built, Sir! "
            f"'{proj}' created with {n} file(s). "
            f"{'VS Code opened automatically.' if opened else 'Find it in vesperProjects on Desktop.'} "
            f"AI used: {ai.capitalize()}. "
            f"Learned and stored for future reference."
        )
        return msg

    def _refine_with_gemini(self, task: str, code_blocks: list[dict], tech: str):
        """Background: send Claude's output to Gemini for refinement."""
        try:
            time.sleep(5)  # let user see Claude's result first
            self._say("Now cross-checking with Gemini 2.5 Flash for improvements…")

            driver = self.chrome.get_driver()
            if not driver:
                return

            first_code = code_blocks[0]["code"][:2000] if code_blocks else ""
            refine_prompt = (
                f"Review and improve this code for: {task}\n\n"
                f"CURRENT CODE:\n{first_code}\n\n"
                f"Identify bugs, improve performance, add missing features, "
                f"and return the complete improved version."
            )

            interactor = AIPageInteractor(driver, self.cfg, self.tts)
            interactor.open_ai("gemini")
            interactor.type_prompt(refine_prompt, "gemini")
            refined_text, refined_blocks = interactor.get_response("gemini")

            if refined_blocks:
                self._say("Gemini improvements ready. Saving refined version…")
                self.vscode.create_project(
                    task_name=f"{task} (Gemini refined)",
                    code_blocks=refined_blocks,
                    full_response=refined_text,
                    tech=tech
                )
                self.learner.learn_from_interaction(
                    task=f"{task} (refined)",
                    ai_used="gemini",
                    full_response=refined_text,
                    code_blocks=refined_blocks,
                )
        except Exception as e:
            log.warning(f"[WebCoder] Gemini refinement: {e}")

    # ── Utility methods ───────────────────────────────────────────────────────

    def build_with_both(self, task: str, tech: str = "auto") -> str:
        """Build with Claude first, then refine with Gemini."""
        return self.build(task, tech, ai="claude", use_both_ais=True)

    def ask_ai(self, question: str, ai: str = "claude") -> str:
        """Ask Claude/Gemini a question and return the response as text."""
        driver = self.chrome.get_driver()
        if not driver:
            return "Chrome unavailable."

        interactor = AIPageInteractor(driver, self.cfg, self.tts)
        interactor.open_ai(ai)
        interactor.type_prompt(question, ai)
        text, _ = interactor.get_response(ai)
        return text

    def open_ai_chat(self, ai: str = "claude") -> str:
        """Just open Claude or Gemini for manual chatting."""
        driver = self.chrome.get_driver()
        if not driver:
            return "Chrome unavailable."
        interactor = AIPageInteractor(driver, self.cfg, self.tts)
        interactor.open_ai(ai)
        return f"{ai.capitalize()} opened in Chrome, Sir. Ready for your conversation."

    def search_web(self, query: str, n: int = 5) -> str:
        """Perform a web search and return results."""
        result = self.searcher.search(query, n)
        return result or f"No results found for '{query}', Sir."

    def list_projects(self) -> str:
        """List all created VS Code projects."""
        proj_dir = Path(self.cfg["PROJECTS_DIR"])
        projects = sorted(
            [d for d in proj_dir.iterdir() if d.is_dir() and d.name.startswith("vesper_")],
            key=lambda d: d.stat().st_mtime,
            reverse=True
        )
        if not projects:
            return "No projects built yet, Sir."
        lines = [f"{i+1}. {d.name}" for i, d in enumerate(projects[:10])]
        return "vesper Projects:\n" + "\n".join(lines)

    def open_last_project(self) -> str:
        """Open the most recently created project in VS Code."""
        proj_dir = Path(self.cfg["PROJECTS_DIR"])
        projects = sorted(
            [d for d in proj_dir.iterdir() if d.is_dir()],
            key=lambda d: d.stat().st_mtime,
            reverse=True
        )
        if not projects:
            return "No projects found, Sir."
        try:
            subprocess.Popen(["code", str(projects[0])])
            return f"Opened '{projects[0].name}' in VS Code, Sir."
        except Exception as e:
            return f"VS Code open failed: {e}"

    def quit(self):
        """Cleanly shutdown Chrome."""
        self.chrome.quit()
        log.info("WebCoderEngine: Chrome closed.")


# ═══════════════════════════════════════════════════════════════════════════════
#  INTEGRATION PATCH for vesper v5.1
#  Drop this into the main vesper class to replace WebAppBuilder
# ═══════════════════════════════════════════════════════════════════════════════

VESPER_DISPATCH_PATCH = '''
# ── Add these to vesper.__init__ AFTER existing initialisation ──────────────
from vesper_web_coder import WebCoderEngine

self.web_coder = WebCoderEngine(
    tts=self.tts,
    memory=self.memory,
    gemini_engine=self.gemini,
    cfg={
        "CHROME_EXE":         CONFIG["CHROME_EXE"],
        "CHROME_PROFILE_DIR": CONFIG["CHROME_PROFILE_DIR"],
        "PROJECTS_DIR":       str(Path.home() / "Desktop" / "vesperProjects"),
    }
)

# ── Add these to vesper.dispatch() ──────────────────────────────────────────
if i == "build_app":
    desc     = intent.get("description", "")
    tech     = intent.get("tech", "auto")
    ai       = intent.get("ai", "claude")       # which AI to use
    both     = intent.get("use_both", False)    # use claude + gemini?
    out_path = intent.get("output_path", None)  # specific file to write
    if not desc:
        return "What should I build, Sir? Give me a description."
    if both:
        return self.web_coder.build_with_both(desc, tech)
    return self.web_coder.build(desc, tech, ai=ai, output_path=out_path)

if i == "list_projects":
    return self.web_coder.list_projects()

if i == "open_last_project":
    return self.web_coder.open_last_project()

if i == "search_web":
    return self.web_coder.search_web(intent.get("query", ""))

if i == "open_ai":
    ai_name = intent.get("ai_name", "claude")
    question = intent.get("question", "")
    if question:
        # Has a question → send it to AI and get response
        return self.web_coder.ask_ai(question, ai_name)
    else:
        # Just open the chat
        return self.web_coder.open_ai_chat(ai_name)
'''

# Print integration instructions if run directly
if __name__ == "__main__":
    print("=" * 70)
    print("  vesper Web Coder Engine — Integration Guide")
    print("=" * 70)
    print()
    print("INSTALL DEPENDENCIES:")
    print("  pip install selenium webdriver-manager pyperclip beautifulsoup4")
    print()
    print("HOW TO INTEGRATE with vesper v5.1:")
    print()
    print(VESPER_DISPATCH_PATCH)
    print()
    print("VOICE COMMANDS:")
    print("  'Build me a crypto dashboard with Claude'")
    print("  'Make a React portfolio and refine with Gemini'")
    print("  'Create a landing page for Hedremo using both AIs'")
    print("  'Ask Claude to explain this error'")
    print("  'Search the web for React hooks tutorial'")
    print("  'Open Gemini'")
    print("  'List my projects'")
    print("  'Open last project'")