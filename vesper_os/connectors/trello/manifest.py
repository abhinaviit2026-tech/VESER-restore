from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="trello",
    version="1.0.0",
    connector_class="vesper_os.connectors.trello.connector:TrelloConnector",
    description="Create Trello cards and list boards.",
    auth="apikey",
    env_vars=["KEY", "TOKEN"],         # VESPER_TRELLO_KEY + VESPER_TRELLO_TOKEN
    pip_requires=["requests"],
    lazy=True,
    tags=["productivity", "tasks"],
)
