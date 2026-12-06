from __future__ import annotations

from pathlib import Path

from disk_index import DiskIndex


def test_indexes_nested_hidden_files_and_folders(tmp_path: Path):
    drive = tmp_path / "drive"
    report = drive / "Projects" / "Archive" / "Quarterly Report 2026.pdf"
    hidden = drive / ".private" / "notes.txt"
    report.parent.mkdir(parents=True)
    hidden.parent.mkdir(parents=True)
    report.write_text("report body is not indexed", encoding="utf-8")
    hidden.write_text("secret body is not indexed", encoding="utf-8")

    index = DiskIndex(tmp_path / "index.sqlite", roots=[drive], platform_name="nt")
    count = index.refresh()

    assert count >= 5
    assert index.search("quarterly report") == [str(report)]
    assert index.search("archive") == [str(report.parent)]
    assert index.search("notes", files_only=True) == [str(hidden)]
    assert index.search("report body") == []


def test_refresh_removes_deleted_paths_but_keeps_new_paths(tmp_path: Path):
    drive = tmp_path / "drive"
    drive.mkdir()
    old = drive / "old-file.txt"
    old.write_text("old", encoding="utf-8")
    index = DiskIndex(tmp_path / "index.sqlite", roots=[drive])
    index.refresh()
    assert index.search("old file") == [str(old)]

    old.unlink()
    new = drive / "new-file.txt"
    new.write_text("new", encoding="utf-8")
    index.refresh()

    assert index.search("old file") == []
    assert index.search("new file") == [str(new)]


def test_disk_and_file_location_voice_intents():
    from vesper import IntentParser

    parser = IntentParser()
    assert parser.parse("poora SSD scan karo") == {"intent": "disk_scan"}
    assert parser.parse("SSD scan status batao") == {"intent": "disk_status"}
    assert parser.parse("Quarterly Report 2026 file kahan hai") == {
        "intent": "file_search", "query": "quarterly report 2026"
    }
    assert parser.parse("check invoice.pdf file hai ya nahi") == {
        "intent": "file_search", "query": "invoice.pdf"
    }
