"""Secure Sketchfab asset import/cache for the VESPER AR studio."""
from __future__ import annotations

import json
import os
import re
import shutil
import uuid
import zipfile
from pathlib import Path

from .online_catalog import OnlineCatalog


SKETCHFAB_UID = re.compile(r"(?<![a-f0-9])([a-f0-9]{32})(?![a-f0-9])", re.IGNORECASE)
SAFE_ASSET_ID = re.compile(r"^[a-f0-9]{32}$")
MAX_CHUNK_BYTES = 1024 * 1024


def parse_sketchfab_uid(value: str) -> str:
    """Accept a Sketchfab URL, ``sketchfab:<uid>``, or a bare model UID."""
    match = SKETCHFAB_UID.search((value or "").strip())
    if not match:
        raise ValueError("Paste a Sketchfab model URL or its 32-character model ID.")
    return match.group(1).lower()


class ARAssetStore:
    """Downloads licensed Sketchfab glTF assets and exposes bounded byte ranges."""

    def __init__(self, root: str | Path | None = None, catalog: OnlineCatalog | None = None):
        designforge_root = Path(os.getenv("DESIGNFORGE_DATA_DIR", "data/designforge"))
        self.root = Path(root or designforge_root / "ar_imports").resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.catalog = catalog or OnlineCatalog()

    @property
    def sketchfab_configured(self) -> bool:
        return bool(self.catalog.sketchfab_token)

    def capabilities(self) -> dict:
        return {
            "sketchfab_configured": self.sketchfab_configured,
            "formats": ["glb", "gltf"],
            "max_asset_mb": int(os.getenv("DESIGNFORGE_ASSET_MAX_MB", "250")),
            "chunk_bytes": MAX_CHUNK_BYTES,
        }

    def _directory(self, asset_id: str) -> Path:
        asset_id = (asset_id or "").lower()
        if not SAFE_ASSET_ID.fullmatch(asset_id):
            raise ValueError("Invalid AR asset ID.")
        directory = (self.root / asset_id).resolve()
        if self.root not in directory.parents:
            raise ValueError("Invalid AR asset path.")
        return directory

    def _manifest(self, asset_id: str) -> dict:
        directory = self._directory(asset_id)
        manifest_path = directory / "ar_manifest.json"
        manifest = json.loads(manifest_path.read_text("utf-8"))
        payload = (directory / manifest["payload"]).resolve()
        if directory not in payload.parents or not payload.is_file():
            raise FileNotFoundError("Cached AR payload is missing.")
        manifest["size"] = payload.stat().st_size
        return manifest

    def import_sketchfab(self, source: str) -> dict:
        uid = parse_sketchfab_uid(source)
        try:
            return self._manifest(uid)
        except (FileNotFoundError, json.JSONDecodeError, KeyError):
            pass

        if not self.sketchfab_configured:
            raise RuntimeError(
                "Sketchfab download access is not configured. Add SKETCHFAB_API_TOKEN "
                "to VESPER's local .env, then restart the backend."
            )

        candidate = self.catalog._get_sketchfab(uid, source)  # noqa: SLF001
        if not candidate:
            raise RuntimeError(
                "That Sketchfab model is unavailable, not downloadable, or uses an unsupported license."
            )

        target = self._directory(uid)
        staging = (self.root / f".{uid}.{uuid.uuid4().hex}.tmp").resolve()
        if self.root not in staging.parents:
            raise ValueError("Invalid staging path.")
        staging.mkdir(parents=False)
        try:
            main, download_manifest = self.catalog.download(candidate, staging)
            main = main.resolve()
            if staging not in main.parents or main.suffix.lower() not in {".glb", ".gltf"}:
                raise RuntimeError("Sketchfab returned no usable GLB/glTF scene.")

            entrypoint = main.relative_to(staging).as_posix()
            if main.suffix.lower() == ".glb":
                payload = main
                payload_kind = "glb"
                mime = "model/gltf-binary"
            else:
                payload = staging / "model_bundle.zip"
                with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
                    for item in staging.rglob("*"):
                        if not item.is_file() or item == payload or item.name == "asset.zip":
                            continue
                        bundle.write(item, item.relative_to(staging).as_posix())
                payload_kind = "gltf-package"
                mime = "application/zip"

            manifest = {
                "asset_id": uid,
                "source": "sketchfab",
                "name": candidate.get("name") or uid,
                "author": candidate.get("author") or "",
                "license": candidate.get("license") or "",
                "viewer_url": candidate.get("viewer_url") or f"https://sketchfab.com/models/{uid}",
                "face_count": candidate.get("face_count") or 0,
                "entrypoint": entrypoint,
                "payload": payload.name,
                "payload_kind": payload_kind,
                "mime": mime,
                "size": payload.stat().st_size,
                "sha256": download_manifest.get("sha256", ""),
            }
            (staging / "ar_manifest.json").write_text(
                json.dumps(manifest, indent=2), encoding="utf-8"
            )

            try:
                os.replace(staging, target)
            except FileExistsError:
                # Another client completed the same immutable UID while we downloaded.
                shutil.rmtree(staging, ignore_errors=True)
            return self._manifest(uid)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise

    def read_chunk(self, asset_id: str, offset: int, length: int) -> tuple[dict, bytes, bool]:
        manifest = self._manifest(asset_id)
        offset = max(0, int(offset))
        length = max(1, min(int(length), MAX_CHUNK_BYTES))
        if offset > manifest["size"]:
            raise ValueError("AR asset offset is outside the payload.")
        payload = self._directory(asset_id) / manifest["payload"]
        with payload.open("rb") as stream:
            stream.seek(offset)
            data = stream.read(length)
        return manifest, data, offset + len(data) >= manifest["size"]
