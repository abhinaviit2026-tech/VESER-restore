from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(name="communications", version="2.0.0",
    connector_class="vesper_os.connectors.communications.connector:CommunicationsConnector",
    description="Permissioned, persistent WhatsApp Business, Instagram Professional and Gmail agents.",
    auth="optional", lazy=False, tags=["messaging", "agents", "official-api", "background"])
