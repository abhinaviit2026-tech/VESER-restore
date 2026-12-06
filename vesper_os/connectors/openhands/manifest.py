from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="openhands",
    version="1.0.0",
    connector_class="vesper_os.connectors.openhands.connector:OpenHandsConnector",
    description="Isolated coding worker using OpenHands (formerly OpenDevin). "
                "Delegates coding tasks without merging into VESPER's core.",
    auth="none",
    lazy=True,
    tags=["coding", "development", "ai"],
)
