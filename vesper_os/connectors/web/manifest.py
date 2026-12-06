from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="web",
    version="1.0.0",
    connector_class="vesper_os.connectors.web.connector:WebConnector",
    description="Search the web, scrape pages, and extract text from PDFs.",
    auth="apikey",                     # optional: works keyless via DuckDuckGo
    env_vars=[],                       # SERPAPI_KEY / BING_KEY optional, read at runtime
    pip_requires=["requests", "beautifulsoup4", "pypdf"],
    lazy=True,
    tags=["web", "research", "core"],
)
