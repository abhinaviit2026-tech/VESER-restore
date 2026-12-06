from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(
    name="researcher",
    version="1.0.0",
    connector_class="vesper_os.connectors.researcher.connector:ResearcherConnector",
    description="Deep research worker using GPT Researcher — produces detailed, "
                "sourced research reports on any topic.",
    auth="none",
    lazy=True,
    tags=["research", "web", "ai"],
    pip_requires=["gpt-researcher"],
)
