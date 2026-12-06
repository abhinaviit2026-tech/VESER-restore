from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="linear",
    version="1.0.0",
    connector_class="vesper_os.connectors.linear.connector:LinearConnector",
    description="Create and list issues in Linear (GraphQL API).",
    auth="apikey",
    env_vars=["API_KEY"],              # VESPER_LINEAR_API_KEY
    pip_requires=["requests"],
    lazy=True,
    tags=["developer", "productivity"],
)
