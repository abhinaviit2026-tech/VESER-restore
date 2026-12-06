from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="browser_use",
    version="1.0.0",
    connector_class="vesper_os.connectors.browser_use.connector:BrowserUseConnector",
    description="Production-grade autonomous browser agent using browser-use. "
                "Navigate, click, fill forms, extract data with natural language.",
    auth="none",
    lazy=True,
    tags=["web", "automation", "browser"],
    pip_requires=["browser-use"],
)
