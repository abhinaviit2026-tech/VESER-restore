"""Small local store for explicitly saved Atlas places, shared by PC and Android."""
from __future__ import annotations

import json
import os
import threading
import uuid
from pathlib import Path

_LOCK = threading.RLock()
ROOT = Path(__file__).resolve().parents[2] / "data" / "atlas"


def _path() -> Path:
    return Path(os.getenv("VESPER_ATLAS_DATA_DIR", str(ROOT))).resolve() / "saved_places.json"


def get_saved_places() -> dict[str, dict]:
    with _LOCK:
        path = _path()
        return json.loads(path.read_text("utf-8")) if path.exists() else {}


def save_place(name: str, place: dict) -> dict:
    name = name.strip()
    if not 1 <= len(name) <= 80:
        raise ValueError("Saved place name must be 1 to 80 characters")
    lat, lon = float(place["lat"]), float(place["lon"])
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("Invalid saved location")
    normalized = {"name": str(place.get("name") or name)[:120],
                  "label": str(place.get("label") or name)[:240],
                  "lat": lat, "lon": lon}
    with _LOCK:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        saved = get_saved_places()
        saved[name] = normalized
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        temporary.write_text(json.dumps(saved, indent=2), encoding="utf-8")
        os.replace(temporary, path)
    return normalized


def delete_place(name: str) -> bool:
    with _LOCK:
        path = _path()
        saved = get_saved_places()
        if name not in saved:
            return False
        del saved[name]
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        temporary.write_text(json.dumps(saved, indent=2), encoding="utf-8")
        os.replace(temporary, path)
        return True
