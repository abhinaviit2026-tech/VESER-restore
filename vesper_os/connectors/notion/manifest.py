from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="notion",
    version="1.0.0",
    connector_class="vesper_os.connectors.notion.connector:NotionConnector",
    description="Create pages, append notes, and search your Notion workspace.",
    auth="apikey",
    env_vars=["API_KEY"],              # VESPER_NOTION_API_KEY (an internal integration secret)
    pip_requires=["requests"],
    lazy=True,
    tags=["productivity", "notes"],
)
