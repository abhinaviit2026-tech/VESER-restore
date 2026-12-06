from vesper_os.core.manifest import Manifest

MANIFEST = Manifest(name="semantic_memory", version="1.0.0",
                    connector_class="vesper_os.connectors.semantic_memory.connector:MemoryConnector",
                    description="Save and recall explicitly requested memories.", auth="none")
