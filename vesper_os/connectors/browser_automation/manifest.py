from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="browser",
    version="1.0.0",
    connector_class="vesper_os.connectors.browser_automation.connector:BrowserConnector",
    description="Open URLs and run autonomous browser tasks (reuses the monolith's agent).",
    auth="none",
    lazy=True,
    tags=["web", "automation"],
)
