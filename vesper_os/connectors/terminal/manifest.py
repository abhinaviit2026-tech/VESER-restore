from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="terminal",
    version="1.0.0",
    connector_class="vesper_os.connectors.terminal.connector:TerminalConnector",
    description="Run shell commands on the local machine (allowlisted by default).",
    auth="none",
    lazy=False,
    tags=["developer"],
)
