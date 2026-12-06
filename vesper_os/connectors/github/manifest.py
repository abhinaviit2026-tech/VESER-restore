from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="github",
    version="1.0.0",
    connector_class="vesper_os.connectors.github.connector:GitHubConnector",
    description="Search repos, read/create issues, open PRs and read files on GitHub.",
    auth="apikey",
    env_vars=["TOKEN"],                # VESPER_GITHUB_TOKEN (a personal access token)
    pip_requires=["requests"],
    lazy=True,
    tags=["developer"],
)
