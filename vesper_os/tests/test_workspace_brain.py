from pathlib import Path
import zipfile

from workspace_brain import WorkspaceBrain


def make_brain(tmp_path): return WorkspaceBrain(tmp_path, tmp_path / ".brain")


def test_indexes_filename_content_projects_and_relationships(tmp_path: Path):
    (tmp_path / "package.json").write_text('{"dependencies":{"react":"1"}}')
    src = tmp_path / "src"; src.mkdir()
    (src / "router.py").write_text("import sqlite3\n# Gemini routing implementation\ndef route(): pass")
    brain = make_brain(tmp_path); result = brain.scan()
    assert result["indexed"] == 2
    assert brain.search("router")[0]["name"] == "router.py"
    assert any(x["name"] == "router.py" for x in brain.search("Gemini routing"))
    assert brain.projects()[0]["project_root"] == str(tmp_path)
    assert any(x["kind"] == "imports" for x in brain.graph())


def test_duplicate_detection(tmp_path: Path):
    (tmp_path / "a.txt").write_text("same")
    (tmp_path / "b.txt").write_text("same")
    brain = make_brain(tmp_path); brain.scan()
    assert brain.duplicates()[0]["count"] == 2


def test_delete_uses_private_trash_and_undo_restores(tmp_path: Path):
    file = tmp_path / "keep.txt"; file.write_text("important")
    brain = make_brain(tmp_path); tx = brain.preview("delete", {"path": str(file)})
    brain.commit(tx["id"], f"CONFIRM {tx['id']}"); assert not file.exists()
    assert list(brain.trash.iterdir())
    brain.undo(tx["id"]); assert file.read_text() == "important"


def test_move_preview_commit_and_undo(tmp_path: Path):
    src=tmp_path/"old.txt"; dst=tmp_path/"folder"/"new.txt"; src.write_text("x")
    brain=make_brain(tmp_path); tx=brain.preview("move",{"src":str(src),"dst":str(dst)})
    assert "Move" in tx["preview"]
    brain.commit(tx["id"]); assert dst.exists()
    brain.undo(tx["id"]); assert src.exists() and not dst.exists()


def test_organize_and_undo(tmp_path: Path):
    downloads=tmp_path/"Downloads"; downloads.mkdir(); (downloads/"photo.jpg").write_bytes(b"not-real-image")
    brain=make_brain(tmp_path); tx=brain.preview("organize",{"directory":str(downloads)})
    brain.commit(tx["id"]); assert (downloads/"Images"/"photo.jpg").exists()
    brain.undo(tx["id"]); assert (downloads/"photo.jpg").exists()


def test_xlsx_fallback_extractor(tmp_path: Path):
    book=tmp_path/"routing.xlsx"
    with zipfile.ZipFile(book,"w") as z:
        z.writestr("xl/sharedStrings.xml",'<sst><si><t>Gemini router</t></si></sst>')
        z.writestr("xl/worksheets/sheet1.xml",'<worksheet><c t="s"><v>0</v></c></worksheet>')
    brain=make_brain(tmp_path); text,summary,meta=brain.extract(book)
    assert "Gemini router" in text and meta["format"] == "xlsx"


def test_risky_action_rejects_missing_exact_confirmation(tmp_path: Path):
    file=tmp_path/"protected.txt"; file.write_text("safe")
    brain=make_brain(tmp_path); tx=brain.preview("delete",{"path":str(file)})
    try: brain.commit(tx["id"])
    except PermissionError: pass
    else: raise AssertionError("risky action was accepted without confirmation")
    assert file.exists()


def test_similarity_and_android_mission_plan(tmp_path: Path):
    (tmp_path/"settings.gradle").write_text("rootProject.name='Demo'")
    (tmp_path/"gradlew.bat").write_text("@echo off")
    (tmp_path/"report-final.txt").write_text("same report")
    (tmp_path/"report-copy.txt").write_text("same report")
    brain=make_brain(tmp_path); brain.scan()
    similar=brain.similar(tmp_path/"report-final.txt")
    assert similar[0]["reason"] == "identical content"
    plan=brain.android_mission_plan(tmp_path)
    assert plan["platform"] == "android" and plan["requires_confirmation"] is True
