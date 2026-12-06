from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="slack",
    version="1.0.0",
    connector_class="vesper_os.connectors.slack.connector:SlackConnector",
    description="Post messages to Slack channels and read recent messages.",
    auth="apikey",
    env_vars=["BOT_TOKEN"],            # VESPER_SLACK_BOT_TOKEN (xoxb-...)
    pip_requires=["requests"],
    lazy=True,
    tags=["productivity", "messaging"],
)
