"""Authenticated FastAPI sync gateway for VESPER Atlas.

Run with: python -m uvicorn atlas_server:app --host 0.0.0.0 --port 8771
"""
from __future__ import annotations

import asyncio
from collections import deque
import hmac
import json
import os
import time
import threading
import urllib.error
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from vesper_os.atlas.service import calculate_route, search_places
from vesper_os.atlas.places import get_saved_places, save_place, delete_place
from jarvis_server import AUTH_TOKEN

ROOT = Path(__file__).resolve().parent
app = FastAPI(title="VESPER Atlas", version="0.1")
_connections: dict[str, WebSocket] = {}
_locations: dict[str, dict] = {}
_pending_routes: dict[str, dict] = {}
_rate_buckets: dict[tuple[str, str], deque[float]] = {}
_rate_lock = threading.Lock()


def _rate_limit(owner: str, scope: str, limit: int, window: float = 60.0) -> None:
    now = time.monotonic()
    with _rate_lock:
        recent = _rate_buckets.setdefault((owner, scope), deque())
        while recent and now - recent[0] >= window:
            recent.popleft()
        if len(recent) >= limit:
            raise HTTPException(429, f"Atlas {scope} rate limit reached")
        recent.append(now)


def _devices() -> dict:
    try:
        return json.loads((ROOT / "data" / "flagship" / "devices.json").read_text("utf-8")).get("devices", {})
    except (OSError, ValueError):
        return {}


def _identity(token: str) -> str | None:
    if not token:
        return None
    master = AUTH_TOKEN
    if master and hmac.compare_digest(token, master):
        return "desktop"
    for device_id, device in _devices().items():
        if hmac.compare_digest(token, str(device.get("token", ""))):
            return device_id
    return None


def identity(x_jarvis_token: str = Header(default="")) -> str:
    owner = _identity(x_jarvis_token)
    if owner is None:
        raise HTTPException(401, "Pair this device with VESPER first")
    return owner


class RouteRequest(BaseModel):
    locations: list[dict] = Field(min_length=2, max_length=12)
    mode: str = "driving"
    alternatives: int = Field(default=2, ge=0, le=3)
    selected_route: int = Field(default=0, ge=0, le=3)


class SavedPlaceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    place: dict


@app.get("/health")
def health():
    return {"ok": True, "service": "VESPER Atlas"}


@app.get("/search")
async def search(q: str, limit: int = 8, owner: str = Depends(identity)):
    _rate_limit(owner, "search", 30)
    try:
        return {"places": await asyncio.to_thread(search_places, q, limit)}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except (OSError, urllib.error.URLError) as exc:
        raise HTTPException(503, "Photon search service is unavailable") from exc


@app.post("/route")
async def route(body: RouteRequest, owner: str = Depends(identity)):
    _rate_limit(owner, "route", 10)
    try:
        return await asyncio.to_thread(calculate_route, body.locations, body.mode, body.alternatives)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except (OSError, urllib.error.URLError) as exc:
        raise HTTPException(503, "Valhalla routing service is unavailable") from exc


@app.get("/devices")
def devices(owner: str = Depends(identity)):
    if owner != "desktop":
        raise HTTPException(403, "Desktop access required")
    now = time.monotonic()
    return {"devices": [{"id": key, "name": value.get("name", "Android"),
                         "connected": key in _connections,
                         "location": location if location and now - location["updated_mono"] < 60 else None}
                        for key, value in _devices().items()
                        for location in [_locations.get(key)]]}


@app.get("/saved-places")
def saved_places(owner: str = Depends(identity)):
    return {"places": get_saved_places()}


@app.post("/saved-places")
def add_saved_place(body: SavedPlaceRequest, owner: str = Depends(identity)):
    try:
        place = save_place(body.name, body.place)
        return {"name": body.name.strip(), "place": place}
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/saved-places/{name}")
def remove_saved_place(name: str, owner: str = Depends(identity)):
    return {"deleted": delete_place(name)}


@app.post("/devices/{device_id}/route")
async def send_route(device_id: str, body: RouteRequest, owner: str = Depends(identity)):
    if owner != "desktop":
        raise HTTPException(403, "Desktop access required")
    if device_id not in _devices():
        raise HTTPException(404, "Unknown paired device")
    result = await route(body, owner)
    if body.selected_route < len(result["routes"]) and body.selected_route:
        chosen = result["routes"].pop(body.selected_route)
        result["routes"].insert(0, chosen)
    event = {"type": "route", "route": result, "locations": body.locations,
             "sent_at": time.time()}
    socket = _connections.get(device_id)
    if socket:
        await socket.send_json(event)
    else:
        _pending_routes[device_id] = event
    return {"queued": True, "connected": socket is not None}


@app.get("/device/route/pending")
def pending_route(owner: str = Depends(identity)):
    if owner == "desktop":
        raise HTTPException(403, "Paired device required")
    return {"event": _pending_routes.pop(owner, None)}


@app.websocket("/ws")
async def device_socket(socket: WebSocket):
    owner = _identity(socket.headers.get("x-jarvis-token", ""))
    if owner is None or owner == "desktop":
        await socket.close(code=1008)
        return
    await socket.accept()
    _connections[owner] = socket
    if owner in _pending_routes:
        await socket.send_json(_pending_routes.pop(owner))
    try:
        while True:
            message = await socket.receive_json()
            if message.get("type") == "location":
                if message.get("sharing") is not True:
                    _locations.pop(owner, None)
                    continue
                lat, lon = float(message["lat"]), float(message["lon"])
                if -90 <= lat <= 90 and -180 <= lon <= 180:
                    _locations[owner] = {"lat": lat, "lon": lon,
                                         "updated_at": time.time(), "updated_mono": time.monotonic()}
            elif message.get("type") == "stop_sharing":
                _locations.pop(owner, None)
            elif message.get("type") == "ping":
                await socket.send_json({"type": "pong", "time": time.time()})
    except (WebSocketDisconnect, ValueError, KeyError, TypeError):
        pass
    finally:
        if _connections.get(owner) is socket:
            _connections.pop(owner, None)
        _locations.pop(owner, None)
