import json

import pytest

from vesper_os.designforge.ar_assets import ARAssetStore, parse_sketchfab_uid


UID = "442c548d94744641ba279ae94b5f45ec"


def test_parse_sketchfab_url_or_id():
    assert parse_sketchfab_uid(UID) == UID
    assert parse_sketchfab_uid(f"https://sketchfab.com/3d-models/armor-{UID}") == UID
    assert parse_sketchfab_uid(f"sketchfab:{UID.upper()}") == UID


def test_parse_sketchfab_rejects_other_urls():
    with pytest.raises(ValueError):
        parse_sketchfab_uid("https://example.com/not-a-model")


def test_chunk_reads_only_cached_payload(tmp_path):
    store = ARAssetStore(root=tmp_path)
    directory = tmp_path / UID
    directory.mkdir()
    (directory / "model.glb").write_bytes(b"0123456789")
    (directory / "ar_manifest.json").write_text(
        json.dumps({"payload": "model.glb"}), encoding="utf-8"
    )

    manifest, data, eof = store.read_chunk(UID, 2, 4)
    assert manifest["size"] == 10
    assert data == b"2345"
    assert eof is False

    _, data, eof = store.read_chunk(UID, 8, 99)
    assert data == b"89"
    assert eof is True
