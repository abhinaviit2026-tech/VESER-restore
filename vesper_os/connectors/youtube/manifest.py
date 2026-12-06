from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="youtube",
    version="1.0.0",
    connector_class="vesper_os.connectors.youtube.connector:YouTubeConnector",
    description="Search YouTube and play videos. Works keyless; richer with an API key.",
    auth="apikey",
    env_vars=[],                       # VESPER_YOUTUBE_API_KEY optional
    pip_requires=["requests"],
    lazy=True,
    tags=["google", "media"],
)
