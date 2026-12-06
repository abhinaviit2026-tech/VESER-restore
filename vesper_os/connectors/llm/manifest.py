from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="llm",
    version="1.0.0",
    connector_class="vesper_os.connectors.llm.connector:LLMConnector",
    description="Reasoning tools: answer questions, summarize and transform text.",
    auth="none",
    lazy=False,                 # tiny + used by the planner fallback → load eagerly
    tags=["core", "reasoning"],
)
