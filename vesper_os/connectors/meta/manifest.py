from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="meta",
    version="1.0.0",
    connector_class="vesper_os.connectors.meta.connector:MetaConnector",
    description="WhatsApp, Instagram, Facebook and Messenger messaging/posting.",
    auth="none",                       # reuses the monolith's logged-in Selenium sessions
    lazy=True,
    tags=["meta", "messaging", "social"],
)
