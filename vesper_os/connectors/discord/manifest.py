from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="discord",
    version="1.0.0",
    connector_class="vesper_os.connectors.discord.connector:DiscordConnector",
    description="Send messages to Discord via a webhook or bot token.",
    auth="apikey",
    env_vars=["WEBHOOK_URL"],          # or VESPER_DISCORD_BOT_TOKEN + CHANNEL_ID
    pip_requires=["requests"],
    lazy=True,
    tags=["productivity", "messaging"],
)
