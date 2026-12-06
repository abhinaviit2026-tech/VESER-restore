"""Generate and verify local Three.js previews for Vesper's background worker."""

import json
import os
import re
import threading
from base64 import b64encode
from hashlib import sha256
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

IMPORT_MAP = '{"imports":{"three":"/three/three.module.js","three/addons/":"/three/addons/"}}'
IMPORT_MAP_HASH = b64encode(sha256(IMPORT_MAP.encode()).digest()).decode()
WEBSITE_TOOL = {
    "name": "build_website",
    "description": (
        "Use for requests to create a website, landing page, or browser experience, "
        "including Three.js or 3D websites and websites that should open after creation. "
        "Pass the full brief, including subject, style, interactions, and prior context "
        "the user referred to. One call per request. Vesper announces the handoff and outcome aloud."
    ),
    "parameters": {"type": "object", "properties": {
        "request": {"type": "string"},
    }, "required": ["request"]},
}


def is_website_request(text: str) -> bool:
    subject = r"\b(?:web\s*sites?|webpages?|web\s+pages?|landing\s+pages?|three[.\s]*js)\b"
    create = r"\b(?:build|create|make|generate|design|develop|code|bana\w*|bna\w*|बना\S*)\b"
    return bool(re.search(subject, text, re.I) and re.search(create, text, re.I))


def _generate(project: Path, brief: str, repair: str = "", previous: dict | None = None) -> dict:
    from dotenv import dotenv_values
    from google import genai
    from google.genai import types

    voice_settings = dotenv_values(project / "Vesper UI" / ".env")
    keys = dict.fromkeys(filter(None, (
        os.getenv("GEMINI_API_KEY"), voice_settings.get("GEMINI_API_KEY"),
    )))
    if not keys:
        raise RuntimeError("GEMINI_API_KEY is required to generate the website.")
    fields = ("title", "body", "css", "javascript")
    config = types.GenerateContentConfig(
        system_instruction=(
            "Build an original, finished static website tailored to the brief. "
            "Return the page title, semantic body markup, CSS, and one JavaScript module. "
            "The host adds the document shell and loads the stylesheet and module. "
            "Import Three.js with import * as THREE from 'three'. "
            "Standard Three.js addons are available under 'three/addons/', including OrbitControls. "
            "Use no other packages. "
            "Create a substantive WebGL scene with original procedural geometry, materials, lighting, "
            "animation, and useful scroll or pointer interaction where it suits the brief. Render right away. "
            "Use responsive layout, an intentional typographic hierarchy, reduced motion support, "
            "readable content, and working controls. Make the 3D scene reinforce the site's subject. "
            "Create everything locally without asset downloads, CDNs, backend calls, or inline scripts. "
            "Use readable multiline JavaScript with real line breaks and no line comments. "
            "Close every code block and ensure the module is valid JavaScript. "
            "Keep the HTML semantic and all behavior in the module. Use the user's requested language."
        ),
        response_mime_type="application/json",
        response_json_schema={"type": "object", "required": list(fields),
                              "properties": {field: {"type": "string"} for field in fields}},
        max_output_tokens=22000,
    )
    model = os.getenv("VESPER_WEBSITE_MODEL") or os.getenv("GEMINI_MODEL") or "gemini-2.5-flash"
    content = brief
    if repair:
        content += (
            f"\n\nChrome failed to run the previous version with this error: {repair}\n"
            "Inspect the previous source below, fix the cause, and return the complete corrected site. "
            "Replace any single-line JavaScript comments with block comments.\n"
            + json.dumps(previous, ensure_ascii=False)
        )
    for key in keys:
        try:
            with genai.Client(api_key=key, http_options=types.HttpOptions(timeout=150_000)) as client:
                response = client.models.generate_content(model=model, contents=content, config=config)
            page = json.loads(response.text or "{}")
            if not all(isinstance(page.get(field), str) and page[field].strip() for field in fields):
                raise RuntimeError("The website generator returned incomplete source files.")
            return page
        except genai.errors.APIError as exc:
            if exc.code not in (400, 401, 403, 429):
                raise RuntimeError(f"Website generation failed (Gemini HTTP {exc.code}).") from None
            last_code = exc.code
    raise RuntimeError(f"Website generation was rejected by Gemini (HTTP {last_code}).")


class WebsiteAgent:
    def __init__(self, project: Path):
        self.project = project
        self.output = project / "runtime" / "agent_websites"
        self.three = project / "cursor" / "node_modules" / "three"
        self._lock = threading.Lock()
        self._server = None

    def _origin(self) -> str:
        with self._lock:
            if self._server is None:
                self._server = self._serve()
                threading.Thread(target=self._server.serve_forever, daemon=True,
                                 name="vesper-website-preview").start()
            return f"http://127.0.0.1:{self._server.server_port}"

    def _serve(self):
        output, three = self.output, self.three

        class PreviewHandler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                host = f"127.0.0.1:{self.server.server_port}"
                path = urlsplit(self.path).path
                if self.headers.get("Host") != host:
                    self.send_error(403)
                    return
                site = re.fullmatch(r"/([0-9a-f]{10})/(index\.html|style\.css|main\.js)?", path)
                if site:
                    filename = site[2] or "index.html"
                    source = output / site[1] / filename
                elif path in ("/three/three.module.js", "/three/three.core.js"):
                    filename = path.rsplit("/", 1)[1]
                    source = three / "build" / filename
                elif addon := re.fullmatch(r"/three/addons/((?:[\w-]+/)*[\w.-]+\.js)", path):
                    filename = addon[1]
                    source = three / "examples" / "jsm" / filename
                else:
                    self.send_error(404)
                    return
                try:
                    data = source.read_bytes()
                except OSError:
                    self.send_error(404)
                    return
                mime = {"html": "text/html", "css": "text/css", "js": "text/javascript"}
                self.send_response(200)
                self.send_header("Content-Type", mime[filename.rsplit(".", 1)[1]] + "; charset=utf-8")
                self.send_header("X-Content-Type-Options", "nosniff")
                if filename == "index.html":
                    origin = "http://" + host
                    site_url = f"{origin}/{site[1]}"
                    self.send_header("Content-Security-Policy",
                                     "sandbox allow-scripts; default-src 'none'; base-uri 'none'; "
                                     f"script-src {site_url}/main.js {origin}/three/ 'sha256-{IMPORT_MAP_HASH}'; "
                                     f"style-src {site_url}/style.css 'unsafe-inline'; "
                                     "img-src data: blob:; font-src data:; frame-ancestors 'none'")
                else:
                    self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(data)

        return ThreadingHTTPServer(("127.0.0.1", 0), PreviewHandler)

    def build(self, task_id: str, brief: str, progress) -> tuple[str, str]:
        if not all((self.three / "build" / filename).is_file()
                   for filename in ("three.module.js", "three.core.js")):
            raise RuntimeError("Install the dependencies in cursor/ to enable Three.js previews.")
        project = self.output / task_id
        project.mkdir(parents=True, exist_ok=False)
        url = f"{self._origin()}/{task_id}/"
        error = ""
        page = None
        for attempt in range(2):
            progress(25 if attempt == 0 else 70,
                     "Designing the Three.js website" if attempt == 0 else "Repairing the preview")
            page = _generate(self.project, brief, error, page)
            self._write(project, page)
            progress(58 if attempt == 0 else 83, "Checking the Three.js scene in Chrome")
            error = self._verify(url)
            if not error:
                return page["title"].strip()[:100], url
        raise RuntimeError(f"The Three.js preview failed its browser check: {error}")

    @staticmethod
    def _write(project: Path, page: dict) -> None:
        (project / "index.html").write_text(
            '<!doctype html><html><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{escape(page["title"])}</title><link rel="stylesheet" href="./style.css">'
            f'<script type="importmap">{IMPORT_MAP}</script>'
            f'</head><body>{page["body"]}<script type="module" src="./main.js"></script></body></html>',
            encoding="utf-8",
        )
        (project / "style.css").write_text(page["css"], encoding="utf-8")
        (project / "main.js").write_text(page["javascript"], encoding="utf-8")

    @staticmethod
    def _verify(url: str) -> str:
        from playwright.sync_api import TimeoutError, sync_playwright

        errors = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                channel="chrome", timeout=15_000, args=["--enable-unsafe-swiftshader"],
            )
            try:
                page = browser.new_page()
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                # Track use of WebGL separately from canvas size or CSS visibility.
                page.add_init_script("""{
                    const getContext = HTMLCanvasElement.prototype.getContext;
                    HTMLCanvasElement.prototype.getContext = function(type, ...options) {
                        const context = getContext.call(this, type, ...options);
                        if (context && (type === 'webgl2' || type === 'webgl')) {
                            this.dataset.vesperWebgl = '';
                        }
                        return context;
                    };
                }""")
                response = page.goto(url, wait_until="load", timeout=15_000)
                if response is None or not response.ok:
                    return "The local preview did not return a successful HTTP response."
                try:
                    page.locator("canvas[data-vesper-webgl]").first.wait_for(state="visible", timeout=5_000)
                except TimeoutError:
                    return (errors[0] if errors else "No visible WebGL canvas initialized.")[:400]
                return errors[0][:400] if errors else ""
            finally:
                browser.close()
