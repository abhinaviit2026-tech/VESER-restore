from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="temporal",
    version="1.0.0",
    connector_class="vesper_os.connectors.temporal.connector:TemporalConnector",
    description="Durable job engine using Temporal — schedule workflows with "
                "retries, timeouts, cron, and pause/resume.",
    auth="none",
    lazy=True,
    tags=["orchestration", "scheduling", "durable"],
    pip_requires=["temporalio"],
)
