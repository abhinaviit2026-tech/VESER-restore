from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from desktop_launcher import GameCatalog, GameEntry, LaunchResult


def _large_exe(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"MZ" + (b"\0" * 800_000))


def test_catalog_indexes_unpacked_game_and_ignores_setup(tmp_path: Path):
    games = tmp_path / "Games"
    executable = games / "Resident Evil 3" / "re3.exe"
    _large_exe(executable)
    _large_exe(games / "Resident Evil 3" / "setup.exe")

    catalog = GameCatalog(
        tmp_path / "catalog.json", roots=[games], platform_name="nt"
    )
    entries = catalog.refresh()

    assert [(entry.name, entry.launch) for entry in entries] == [
        ("Resident Evil 3", str(executable))
    ]
    assert (tmp_path / "catalog.json").is_file()


def test_catalog_fuzzy_launch_uses_verified_executable_and_working_dir(tmp_path: Path):
    games = tmp_path / "Games"
    executable = games / "Marvels Spider-Man Remastered" / "Spider-Man.exe"
    _large_exe(executable)
    calls = []

    class Process:
        @staticmethod
        def poll():
            return None

    catalog = GameCatalog(
        tmp_path / "catalog.json",
        roots=[games],
        platform_name="nt",
        popen=lambda args, **kwargs: calls.append((args, kwargs)) or Process(),
    )
    catalog.refresh()

    result = catalog.open_game("spider man")

    assert result.ok is True
    assert result.kind == "game"
    assert calls == [([str(executable)], {"cwd": str(executable.parent)})]


def test_catalog_requests_windows_elevation_when_game_requires_admin(tmp_path: Path):
    games = tmp_path / "Games"
    executable = games / "Marvel's Spider-Man 2" / "Spider-Man2.exe"
    _large_exe(executable)
    elevation_calls = []

    def needs_admin(*_args, **_kwargs):
        error = OSError("elevation required")
        error.winerror = 740
        raise error

    catalog = GameCatalog(
        tmp_path / "catalog.json",
        roots=[games],
        platform_name="nt",
        popen=needs_admin,
        shell_execute=lambda *args: elevation_calls.append(args) or 42,
    )
    catalog.refresh()

    result = catalog.open_game("marvel spiderman 2")

    assert result.ok is True
    assert "administrator approval" in result.message
    assert elevation_calls[0][1:3] == ("runas", str(executable))


def test_catalog_uses_game_folder_above_win_x64_and_skips_update_copy(tmp_path: Path):
    games = tmp_path / "Games"
    main = games / "Euro Truck Simulator 2" / "bin" / "win_x64" / "eurotrucks2.exe"
    update = games / "Euro Truck Simulator 2" / "_Update to v1.60" / "eurotrucks2.exe"
    _large_exe(main)
    _large_exe(update)

    catalog = GameCatalog(
        tmp_path / "catalog.json", roots=[games], platform_name="nt"
    )
    entries = catalog.refresh()

    assert [(entry.name, entry.launch) for entry in entries] == [
        ("Euro Truck Simulator 2", str(main))
    ]
    assert catalog.find("euro truck simulator 2")[0].launch == str(main)


def test_game_voice_intents_take_priority_over_youtube():
    from vesper import IntentParser

    parser = IntentParser(game_matcher=lambda name: name in {"minecraft", "resident evil 3"})

    assert parser.parse("Minecraft chalao") == {"intent": "game_open", "name": "minecraft"}
    assert parser.parse("play Resident Evil 3") == {"intent": "game_open", "name": "resident evil 3"}
    assert parser.parse("PC pe kaun kaun se games available hain")["intent"] == "game_list"
    assert parser.parse("games scan karo")["intent"] == "game_scan"
    assert parser.parse("play Tum Hi Ho")["intent"] == "yt_play_direct"


def test_game_and_background_music_bare_and_is_safe_compound_command():
    from vesper import MultitaskEngine

    multitask = MultitaskEngine()
    assert multitask.split(
        "open marvel spiderman2 and play a romantic song of arijit sing in background"
    ) == [
        "open marvel spiderman2",
        "play a romantic song of arijit sing in background",
    ]
    assert multitask.split("play black and white") == ["play black and white"]


def test_game_library_bridge_reuses_verified_catalog(monkeypatch, tmp_path: Path):
    import vesper_bridge

    executable = tmp_path / "Spider-Man2.exe"
    _large_exe(executable)
    entry = GameEntry(
        name="Marvel's Spider-Man 2",
        launch=str(executable),
        install_dir=str(tmp_path),
        source="disk",
    )

    class Catalog:
        def refresh(self):
            return [entry]

        def games(self):
            return [entry]

        def open_game(self, name):
            assert name == "Marvel's Spider-Man 2"
            return LaunchResult(True, "game", name, str(executable), "Launched.")

    engine = SimpleNamespace(
        backend=SimpleNamespace(ctrl=SimpleNamespace(games=Catalog()))
    )
    monkeypatch.setattr(vesper_bridge, "get_vesper_engine", lambda: engine)

    library = vesper_bridge.game_library(refresh=True)
    launched = vesper_bridge.launch_library_game("Marvel's Spider-Man 2")

    assert library["games"][0]["verified"] is True
    assert library["games"][0]["executable"] == "Spider-Man2.exe"
    assert launched["ok"] is True
    assert launched["resolved"] == str(executable)
