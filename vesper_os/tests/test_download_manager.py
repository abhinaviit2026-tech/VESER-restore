import time
import zipfile
from types import SimpleNamespace

import pytest

import vesper
from download_manager import DownloadManager, parse_download_command


@pytest.mark.parametrize(
    ("command", "intent", "source", "destination"),
    [
        ("download kitna hua", "download_status", None, None),
        ("latest download extract karo", "download_extract", "latest download", ""),
        (
            r"extract latest download to C:\Games",
            "download_extract",
            "latest download",
            r"C:\Games",
        ),
        (
            "RAR ke saare parts ek folder me extract kar do",
            "download_extract",
            "latest download",
            "",
        ),
        (
            "GTA V ke rar parts extract kar do",
            "download_extract",
            "GTA V",
            "",
        ),
        (
            "latest download ko c drive me move karo",
            "download_move",
            "latest download",
            "c drive",
        ),
        (
            r"downloads me jo GTA folder hai usko C:\Games me move karo",
            "download_move",
            "GTA folder",
            r"C:\Games",
        ),
    ],
)
def test_parse_download_commands(command, intent, source, destination):
    parsed = parse_download_command(command)
    assert parsed["intent"] == intent
    if source is not None:
        assert parsed["source"] == source
    if destination is not None:
        assert parsed["destination"] == destination


def test_status_combines_partial_file_with_browser_total(tmp_path, monkeypatch):
    partial = tmp_path / "Big Game.iso.crdownload"
    partial.write_bytes(b"x" * 25)
    manager = DownloadManager(tmp_path, tmp_path / "drive-c")
    monkeypatch.setattr(
        manager,
        "_browser_downloads",
        lambda: [{
            "current_path": str(partial),
            "target_path": str(tmp_path / "Big Game.iso"),
            "total_bytes": 100,
            "received_bytes": 25,
            "state": 0,
            "browser": "Chrome",
        }],
    )

    data = manager.status_data()
    assert data["active"][0]["name"] == "Big Game.iso"
    assert data["active"][0]["percent"] == 25.0
    assert "25.0%" in manager.status()


def test_status_measures_growth_between_checks(tmp_path, monkeypatch):
    partial = tmp_path / "video.mkv.part"
    partial.write_bytes(b"x" * 10)
    manager = DownloadManager(tmp_path, tmp_path / "drive-c")
    monkeypatch.setattr(manager, "_browser_downloads", lambda: [])

    manager.status_data()
    time.sleep(0.02)
    partial.write_bytes(b"x" * 110)
    item = manager.status_data()["active"][0]
    assert item["speed_bps"] > 0


def test_extract_latest_zip_and_preserve_existing_destination(tmp_path):
    archive = tmp_path / "release.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("game/readme.txt", "ready")
    destination_root = tmp_path / "C-drive"
    existing = destination_root / "VESPER Downloads" / "release"
    existing.mkdir(parents=True)
    (existing / "keep.txt").write_text("user data", encoding="utf-8")

    manager = DownloadManager(tmp_path, destination_root)
    result = manager.extract("latest download", "c drive", background=False)

    assert result.startswith("Extracted")
    assert (existing / "keep.txt").read_text(encoding="utf-8") == "user data"
    assert (destination_root / "VESPER Downloads" / "release (1)" / "game" / "readme.txt").read_text(
        encoding="utf-8"
    ) == "ready"


def test_extract_blocks_archive_path_traversal(tmp_path):
    archive = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("../escape.txt", "blocked")
    manager = DownloadManager(tmp_path, tmp_path / "drive-c")

    result = manager.extract(str(archive), "", background=False)

    assert result.startswith("Extract failed")
    assert "Unsafe archive path blocked" in result
    assert not (tmp_path.parent / "escape.txt").exists()


def test_extract_latest_multipart_rar_uses_first_volume_and_one_output_folder(
    tmp_path, monkeypatch
):
    first = tmp_path / "release.part1.rar"
    second = tmp_path / "release.part2.rar"
    first.write_bytes(b"first")
    time.sleep(0.02)
    second.write_bytes(b"second")
    manager = DownloadManager(tmp_path, tmp_path / "drive-c")
    extracted_from = []

    def fake_extract_external(source, destination, _job):
        extracted_from.append(source)
        (destination / "payload.bin").write_bytes(b"combined")

    monkeypatch.setattr(manager, "_extract_external", fake_extract_external)

    result = manager.extract("latest download", "", background=False)

    assert result.startswith("Extracted")
    assert extracted_from == [first]
    assert (tmp_path / "release" / "payload.bin").read_bytes() == b"combined"
    assert not (tmp_path / "release.part1").exists()


def test_extract_explicit_later_rar_part_normalizes_to_first_volume(tmp_path, monkeypatch):
    first = tmp_path / "assets.part01.rar"
    second = tmp_path / "assets.part02.rar"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    manager = DownloadManager(tmp_path, tmp_path / "drive-c")
    extracted_from = []

    def fake_extract_external(source, destination, _job):
        extracted_from.append(source)
        (destination / "ready.txt").write_text("yes", encoding="utf-8")

    monkeypatch.setattr(manager, "_extract_external", fake_extract_external)

    result = manager.extract(str(second), "", background=False)

    assert result.startswith("Extracted")
    assert extracted_from == [first]
    assert (tmp_path / "assets" / "ready.txt").read_text(encoding="utf-8") == "yes"


def test_extract_multipart_rar_blocks_active_chrome_volume(tmp_path, monkeypatch):
    (tmp_path / "game.part1.rar").write_bytes(b"first")
    (tmp_path / "game.part2.rar.crdownload").write_bytes(b"in progress")
    manager = DownloadManager(tmp_path, tmp_path / "drive-c")
    monkeypatch.setattr(
        manager,
        "_extract_external",
        lambda *_args: pytest.fail("extractor must not run for an active volume"),
    )

    result = manager.extract("game.part1.rar", "", background=False)

    assert result.startswith("Extract blocked")
    assert "Chrome se download ho raha hai" in result


def test_extract_multipart_rar_blocks_number_gap(tmp_path, monkeypatch):
    (tmp_path / "game.part1.rar").write_bytes(b"first")
    (tmp_path / "game.part3.rar").write_bytes(b"third")
    manager = DownloadManager(tmp_path, tmp_path / "drive-c")
    monkeypatch.setattr(
        manager,
        "_extract_external",
        lambda *_args: pytest.fail("extractor must not run with a missing volume"),
    )

    result = manager.extract("latest download", "", background=False)

    assert result.startswith("Extract blocked")
    assert "volume 2 missing" in result


def test_move_latest_download_to_c_alias_without_overwrite(tmp_path):
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    source = downloads / "setup.exe"
    source.write_text("new", encoding="utf-8")
    drive = tmp_path / "C-drive"
    destination = drive / "VESPER Downloads"
    destination.mkdir(parents=True)
    (destination / "setup.exe").write_text("old", encoding="utf-8")
    manager = DownloadManager(downloads, drive)

    result = manager.move("latest download", "c drive", background=False)

    assert result.startswith("Moved")
    assert (destination / "setup.exe").read_text(encoding="utf-8") == "old"
    assert (destination / "setup (1).exe").read_text(encoding="utf-8") == "new"
    assert not source.exists()


def test_canonical_intent_fast_path_and_dispatch_avoid_gemini():
    assistant = vesper.vesper.__new__(vesper.vesper)
    assistant.parser = vesper.IntentParser()
    assistant.gemini = SimpleNamespace(
        parse_intent=lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("Gemini should not route deterministic downloads")
        )
    )
    assistant.brain = SimpleNamespace(_recent_transcript=lambda: "")
    assistant.ctrl = SimpleNamespace(
        download_extract=lambda source, destination: f"extract:{source}:{destination}",
        download_move=lambda source, destination: f"move:{source}:{destination}",
        download_status=lambda limit: f"status:{limit}",
    )

    intent = assistant.resolve_intent("latest download ko c drive me move karo")
    assert intent["intent"] == "download_move"
    assert assistant.dispatch(intent) == "move:latest download:c drive"
