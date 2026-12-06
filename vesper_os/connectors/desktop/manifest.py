from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="desktop",
    version="1.0.0",
    connector_class="vesper_os.connectors.desktop.connector:DesktopConnector",
    description="Open installed Windows apps, Start Menu apps, websites, URLs, files, and folders.",
    auth="none",
    lazy=False,
    tags=["desktop", "apps", "launcher", "windows", "web"],
)
