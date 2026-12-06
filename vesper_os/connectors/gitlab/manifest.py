from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="gitlab",
    version="1.0.0",
    connector_class="vesper_os.connectors.gitlab.connector:GitLabConnector",
    description="Search projects and create issues on GitLab.",
    auth="apikey",
    env_vars=["TOKEN"],                # VESPER_GITLAB_TOKEN (a personal access token)
    pip_requires=["requests"],
    lazy=True,
    tags=["developer"],
)
