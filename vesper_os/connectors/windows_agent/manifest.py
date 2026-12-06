from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="windows_agent",
    version="1.0.0",
    connector_class="vesper_os.connectors.windows_agent.connector:WindowsAgentConnector",
    description="Reliable Windows UI automation — click, type, find elements, "
                "manage windows, and capture screenshots using pywinauto.",
    auth="none",
    lazy=True,
    tags=["desktop", "automation", "windows"],
)
