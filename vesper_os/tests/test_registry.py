from __future__ import annotations

import pytest

from vesper_os.core.connector import ToolParam, ToolResult, ToolSpec
from vesper_os.core.errors import DuplicateToolError, ToolNotFoundError
from vesper_os.core.registry import ToolRegistry
from vesper_os.tests.mocks import embed_batch


def _spec(name, desc, examples=None):
    return ToolSpec(name=name, description=desc,
                    params=[ToolParam("x", "string", "x")],
                    examples=examples or [], handler=lambda **k: ToolResult.success())


def test_register_and_get():
    r = ToolRegistry()
    r.register("c", _spec("c.a", "do a"))
    assert r.exists("c.a")
    assert r.get("c.a").connector == "c"
    assert len(r) == 1


def test_duplicate_rejected():
    r = ToolRegistry()
    r.register("c", _spec("c.a", "do a"))
    with pytest.raises(DuplicateToolError):
        r.register("d", _spec("c.a", "again"))


def test_unregister_connector():
    r = ToolRegistry()
    r.register("c", _spec("c.a", "a"))
    r.register("c", _spec("c.b", "b"))
    r.unregister_connector("c")
    assert len(r) == 0
    with pytest.raises(ToolNotFoundError):
        r.get("c.a")


def test_gemini_declarations_shape():
    r = ToolRegistry()
    r.register("c", ToolSpec(name="c.a", description="d",
                             params=[ToolParam("q", "string", "q", required=True)],
                             handler=lambda **k: ToolResult.success()))
    decls = r.gemini_declarations()
    fn = decls[0]["function_declarations"][0]
    assert fn["name"] == "c__a"            # dots → __ for gemini safety
    assert fn["parameters"]["required"] == ["q"]


def test_semantic_search_finds_relevant():
    r = ToolRegistry(embed_fn=embed_batch)
    r.register("web", _spec("web.search", "search the web for news",
                            ["find the latest AI news", "google something"]))
    r.register("fs", _spec("filesystem.read", "read a local file",
                           ["read my file", "open a document"]))
    r.build_semantic_index()
    top = r.semantic_search("find the latest news about AI", k=1)
    assert top and top[0].name == "web.search"


def test_semantic_search_lexical_fallback():
    # No embed_fn → token-overlap path must still work.
    r = ToolRegistry()
    r.register("slack", _spec("slack.post", "post a message to slack",
                              ["tell my team on slack"]))
    r.register("gh", _spec("github.create_issue", "open a github issue"))
    r.build_semantic_index()
    top = r.semantic_search("post this to slack", k=1)
    assert top[0].name == "slack.post"
