from __future__ import annotations

from pathlib import Path

import pytest

from desktop_launcher import DesktopLauncher, LaunchResult, parse_open_request


@pytest.mark.parametrize(
    ("text", "target", "kind"),
    [
        ("open chrome", "chrome", "auto"),
        ("Chrome kholo", "Chrome", "auto"),
        ("youtube open karo", "youtube", "auto"),
        ("example.com kholo", "example.com", "auto"),
        ("swiggy website kholo", "swiggy", "website"),
        ("open the calculator", "calculator", "auto"),
        ("calculator khol do", "calculator", "auto"),
        ("open downloads folder", "downloads folder", "auto"),
    ],
)
def test_parse_open_request_english_and_hinglish(text, target, kind):
    request = parse_open_request(text)
    assert request is not None
    assert request.target == target
    assert request.preferred_kind == kind


def test_parse_website_without_target_requests_clarification():
    request = parse_open_request("website open karo")
    assert request is not None
    assert request.target == ""
    assert request.preferred_kind == "website"


def test_parse_does_not_steal_special_open_intents():
    assert parse_open_request("open the last built app") is None
    assert parse_open_request("start typing mode in notepad") is None


def test_open_known_website_uses_canonical_url():
    calls = []

    class Process:
        @staticmethod
        def poll():
            return None

    launcher = DesktopLauncher(
        startfile=lambda _: pytest.fail("website should prefer Chrome"),
        popen=lambda args: calls.append(args) or Process(),
        platform_name="nt",
        which=lambda name: r"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"
        if name == "chrome.exe" else None,
    )
    result = launcher.open_target("youtube")
    assert result.ok is True
    assert result.kind == "website"
    assert result.resolved == "https://www.youtube.com"
    assert calls[-1][-1] == "https://www.youtube.com"


def test_open_website_prefers_visible_chrome_window():
    calls = []

    class Process:
        @staticmethod
        def poll():
            return None

    launcher = DesktopLauncher(
        startfile=lambda _: pytest.fail("website should not use the default browser"),
        popen=lambda args: calls.append(args) or Process(),
        which=lambda name: r"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"
        if name == "chrome.exe" else None,
        platform_name="nt",
    )
    result = launcher.open_target("youtube")
    assert result.ok is True
    assert calls == [[
        r"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
        "--new-window",
        "https://www.youtube.com",
    ]]


def test_open_app_uses_argument_list_without_shell():
    calls = []

    class Process:
        @staticmethod
        def poll():
            return None

    launcher = DesktopLauncher(
        startfile=lambda _: None,
        popen=lambda args: calls.append(args) or Process(),
        which=lambda name: r"C:\Windows\System32\notepad.exe" if name == "notepad.exe" else None,
        platform_name="nt",
    )
    result = launcher.open_target("notepad", "app")
    assert result.ok is True
    assert calls == [[r"C:\Windows\System32\notepad.exe"]]


def test_open_downloads_folder_uses_file_opener(tmp_path: Path):
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    opened = []
    launcher = DesktopLauncher(
        startfile=opened.append,
        platform_name="nt",
        which=lambda _: None,
        environ={"USERPROFILE": str(tmp_path)},
    )
    result = launcher.open_target("downloads folder")
    assert result.ok is True
    assert result.kind == "folder"
    assert opened == [str(downloads)]


def test_unknown_app_fails_honestly():
    class Completed:
        returncode = 0
        stdout = "[]"

    launcher = DesktopLauncher(
        startfile=lambda _: None,
        platform_name="nt",
        which=lambda _: None,
        run=lambda *args, **kwargs: Completed(),
        environ={},
    )
    result = launcher.open_target("definitely missing program", "app")
    assert result.ok is False
    assert "nahi mila" in result.message


def test_bridge_fast_path_does_not_need_planner(monkeypatch):
    import vesper_bridge

    seen = []
    monkeypatch.setattr(vesper_bridge, "monolith_if_ready", lambda: None)
    monkeypatch.setattr(
        vesper_bridge, "get_vesperos",
        lambda: (_ for _ in ()).throw(AssertionError("planner should not load")),
    )
    monkeypatch.setattr(
        vesper_bridge.LAUNCHER,
        "open_target",
        lambda target, preferred_kind="auto": LaunchResult(
            True, "app", target, "notepad.exe", "notepad open kar diya."
        ),
    )
    monkeypatch.setattr(vesper_bridge, "emit", seen.append)
    monkeypatch.setattr(vesper_bridge.CONTINUITY, "observe", lambda *args, **kwargs: None)

    reply = vesper_bridge.SESSION.run_command("notepad kholo", speak=False)
    assert reply == "notepad open kar diya."
    assert any(item.get("type") == "launch_result" and item.get("ok") for item in seen)


def test_3d_creation_goes_directly_to_sketchfab_designforge(monkeypatch):
    import vesper_bridge

    seen = []
    requests = []

    class Job:
        def model_dump(self, **_kwargs):
            return {"id": "a" * 32, "state": "queued", "original_prompt": requests[-1]}

    class Forge:
        @staticmethod
        def create(prompt, formats):
            requests.append((prompt, formats))
            return Job()

    monkeypatch.setattr(vesper_bridge, "monolith_if_ready", lambda: None)
    monkeypatch.setattr(vesper_bridge, "emit", seen.append)
    monkeypatch.setattr(vesper_bridge, "DESIGNFORGE", Forge())
    monkeypatch.setattr(vesper_bridge.CONTINUITY, "observe", lambda *args, **kwargs: None)

    session = object.__new__(vesper_bridge.VoiceSession)
    reply = session.run_command("Iron Man jaisa complete 3d armor model banao", speak=False)

    assert requests == [("Iron Man jaisa complete 3d armor model banao", ["glb", "blend"])]
    assert "Sketchfab catalog" in reply
    assert any(event.get("type") == "designforge_open" for event in seen)


def test_start_sketchfab_model_rejects_vague_placeholder_and_forwards_queries(monkeypatch):
    import vesper_bridge
    import vesper_live

    assert "3D MODEL CHOOSING & DESIGNFORGE" in vesper_live.SYSTEM_PROMPT

    seen = []
    calls = []

    class Job:
        def model_dump(self, **_kwargs):
            return {"id": "d" * 32, "state": "queued"}

    class Forge:
        @staticmethod
        def create(prompt, formats, search_queries=None):
            calls.append((prompt, formats, search_queries))
            return Job()

    monkeypatch.setattr(vesper_bridge, "emit", seen.append)
    monkeypatch.setattr(vesper_bridge, "DESIGNFORGE", Forge())

    vague_reply = vesper_bridge.VoiceSession._start_sketchfab_model("the assisted 3D model")
    assert "Kaunsa exact 3D model" in vague_reply
    assert calls == []

    vesper_bridge.VoiceSession._start_sketchfab_model(
        "Iron Man Mark 85 iconic red and gold armor suit",
        search_queries=["Iron Man Mark 85", "Iron Man Endgame"],
    )
    assert calls == [(
        "Iron Man Mark 85 iconic red and gold armor suit",
        ["glb", "blend"],
        ["Iron Man Mark 85", "Iron Man Endgame"],
    )]
