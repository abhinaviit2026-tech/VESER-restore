from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="filesystem",
    version="1.0.0",
    connector_class="vesper_os.connectors.filesystem.connector:FilesystemConnector",
    description="Read, write, create folders, search, list and move files on the local machine.",
    auth="none",
    lazy=False,
    tags=["developer", "core"],
)
