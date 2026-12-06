from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="docker",
    version="1.0.0",
    connector_class="vesper_os.connectors.docker.connector:DockerConnector",
    description="List, start, stop containers and read logs via the local Docker daemon.",
    auth="none",
    pip_requires=["docker"],           # falls back to the docker CLI if SDK absent
    lazy=True,
    tags=["developer"],
)
