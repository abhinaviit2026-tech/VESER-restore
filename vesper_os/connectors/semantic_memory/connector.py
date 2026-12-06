from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec
from vesper_os.core.vector_memory import QdrantMemory


class MemoryConnector(Connector):
    name = "semantic_memory"
    memory = None

    def tools(self):
        return self.bind_tools([
            ToolSpec(name="semantic_memory.save", description="Remember a fact for later.",
                     params=[ToolParam("text", "string", "Fact", required=True)], handler=self.save),
            ToolSpec(name="semantic_memory.recall", description="Recall matching saved facts.",
                     params=[ToolParam("query", "string", "Search", required=True)],
                     handler=self.recall, side_effects=False),
        ])

    def backend(self):
        if self.memory is None:
            from vesper_os.bridge.legacy import _hash_embed
            self.memory = QdrantMemory(_hash_embed)
        if not self.memory._using_qdrant:
            raise RuntimeError("Persistent Qdrant memory unavailable")
        return self.memory

    def save(self, text):
        self.backend().store("fact", text)
        return ToolResult.success(summary="Fact saved.", value=text)

    def recall(self, query):
        matches = self.backend().search(query, role_filter="fact")
        facts = [item["text"] for item in matches if item["score"] > 0]
        return ToolResult.success(value=facts, summary="\n".join(facts) or "No matching facts.")
