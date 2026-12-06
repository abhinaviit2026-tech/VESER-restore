"""Photon and Valhalla adapters with normalized, validated Atlas results."""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

# Public community endpoints are suitable for a private development preview.
# Set both variables to self-hosted services before any broad deployment.
PHOTON_URL = os.getenv("VESPER_PHOTON_URL", "https://photon.komoot.io").rstrip("/")
VALHALLA_URL = os.getenv("VESPER_VALHALLA_URL", "https://valhalla1.openstreetmap.de").rstrip("/")


def _json_request(url: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json",
                                                       "User-Agent": "VESPER-Atlas/1.0"})
    with urllib.request.urlopen(request, timeout=8) as response:
        return json.load(response)


def search_places(query: str, limit: int = 8, lat: float | None = None,
                  lon: float | None = None) -> list[dict]:
    query = query.strip()
    if not 2 <= len(query) <= 160:
        raise ValueError("Search query must be 2 to 160 characters")
    params = {"q": query, "limit": max(1, min(int(limit), 12))}
    if lat is not None and lon is not None:
        if not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise ValueError("Invalid location bias")
        params.update({"lat": lat, "lon": lon})
    raw = _json_request(f"{PHOTON_URL}/api?{urllib.parse.urlencode(params)}")
    places = []
    for feature in raw.get("features", []):
        coords = feature.get("geometry", {}).get("coordinates", [])
        if len(coords) < 2:
            continue
        props = feature.get("properties", {})
        label = ", ".join(str(props[key]) for key in ("name", "street", "city", "state", "country")
                           if props.get(key))
        places.append({"id": str(props.get("osm_id", "")), "name": props.get("name") or label,
                       "label": label, "lat": coords[1], "lon": coords[0],
                       "type": props.get("type", "")})
    return places


def calculate_route(locations: list[dict], mode: str = "driving", alternatives: int = 2) -> dict:
    if not 2 <= len(locations) <= 12:
        raise ValueError("A route needs 2 to 12 stops")
    points = []
    for point in locations:
        lat, lon = float(point["lat"]), float(point["lon"])
        if not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise ValueError("Invalid route coordinate")
        points.append({"lat": lat, "lon": lon})
    costing = {"driving": "auto", "walking": "pedestrian", "cycling": "bicycle"}.get(mode)
    if costing is None:
        raise ValueError("Mode must be driving, walking, or cycling")
    raw = _json_request(f"{VALHALLA_URL}/route", {"locations": points, "costing": costing,
                                                   "directions_options": {"units": "kilometers"},
                                                   "shape_format": "geojson", "alternates": max(0, min(alternatives, 3))})
    routes = []
    for trip in [raw.get("trip", {})] + [item.get("trip", {}) for item in raw.get("alternates", [])]:
        if not trip.get("legs"):
            continue
        geometry = []
        instructions = []
        for leg in trip["legs"]:
            shape = leg.get("shape", [])
            if isinstance(shape, str):
                try:
                    shape = json.loads(shape).get("coordinates", [])
                except ValueError:
                    shape = []
            elif isinstance(shape, dict):
                shape = shape.get("coordinates", [])
            geometry.extend(shape)
            instructions.extend({"text": move.get("instruction", ""),
                                 "distance_km": move.get("length", 0),
                                 "time_sec": move.get("time", 0)}
                                for move in leg.get("maneuvers", []))
        routes.append({"distance_km": trip.get("summary", {}).get("length", 0),
                       "duration_sec": trip.get("summary", {}).get("time", 0),
                       "geometry": {"type": "LineString", "coordinates": geometry},
                       "instructions": instructions})
    if not routes:
        raise ValueError("No route found")
    return {"mode": mode, "routes": routes, "provider": "Valhalla"}
