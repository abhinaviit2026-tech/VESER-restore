import pytest

from capability_self_model import CapabilitySelfModel


def make_workspace(root):
    (root / "vesper_os" / "connectors" / "demo").mkdir(parents=True)
    (root / "cursor" / "src").mkdir(parents=True)
    (root / "vesper.py").write_text(
        '"""Core."""\nvesper_TOOLS=[{"function_declarations":[{"name":"open_app","description":"Open app"}]}]\nclass Vesper: pass\n',
        encoding="utf-8")
    (root / "vesper_bridge.py").write_text('def route(mtype):\n    if mtype == "health": return True\n', encoding="utf-8")
    for name in ("continuity_core.py", "workspace_brain.py", "flagship_services.py"):
        (root / name).write_text(f'"""{name}."""\n', encoding="utf-8")
    (root / "vesper_os" / "connectors" / "demo" / "manifest.py").write_text("", encoding="utf-8")
    (root / "vesper_os" / "connectors" / "demo" / "connector.py").write_text(
        'ToolSpec(name="demo.read", description="Read demo")\n', encoding="utf-8")
    (root / "cursor" / "src" / "App.jsx").write_text("export default function App() { return null; }", encoding="utf-8")


def test_self_model_discovers_tools_files_and_ui(tmp_path):
    make_workspace(tmp_path)
    model = CapabilitySelfModel(tmp_path)
    state = model.scan()
    assert {x["name"] for x in state["tools"]} >= {"open_app", "demo.read"}
    assert state["counts"]["components"] == 1
    info = model.inspect_file("vesper.py")
    assert info["exists"] and "Vesper" in info["classes"]
    assert "executable tools" in model.answer_query("what can you do")


def test_self_model_detects_and_announces_real_update(tmp_path):
    make_workspace(tmp_path)
    model = CapabilitySelfModel(tmp_path); model.scan()
    bridge = tmp_path / "vesper_bridge.py"
    bridge.write_text(bridge.read_text(encoding="utf-8") + '\nif mtype == "new_feature": pass\n', encoding="utf-8")
    state = model.scan()
    assert "new_feature" in state["last_diff"]["added_protocols"]
    assert "update detect" in state["announcement"]
    model.acknowledge()
    assert model.state()["announcement"] == ""


def test_self_inspection_cannot_escape_workspace(tmp_path):
    make_workspace(tmp_path)
    model = CapabilitySelfModel(tmp_path)
    with pytest.raises(PermissionError):
        model.inspect_file("../outside.txt")
