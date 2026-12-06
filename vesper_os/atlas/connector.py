"""Keyless VESPER Atlas tools using Photon and Valhalla."""
from __future__ import annotations

import json
import os
import urllib.request

from vesper_os.atlas.service import search_places, calculate_route
from vesper_os.atlas.places import get_saved_places, save_place
from vesper_os.core.connector import Connector, ToolParam, ToolResult, ToolSpec


class MapsConnector(Connector):
    name = "maps"

    def health_check(self):
        return True, "Photon and Valhalla endpoints are configured; availability is checked per request"

    def tools(self):
        return self.bind_tools([
            ToolSpec(name="maps.geocode", description="Find a place with Photon OpenStreetMap search.",
                params=[ToolParam("place", "string", "place name", required=True)],
                returns="place and coordinates", examples=["where is Patna Junction"],
                side_effects=False, handler=self._geocode),
            ToolSpec(name="maps.search_places", description="Search places with Photon.",
                params=[ToolParam("query", "string", "place query", required=True)],
                returns="matching places", examples=["find hospitals in Patna"],
                side_effects=False, handler=self._search),
            ToolSpec(name="maps.directions", description="Calculate a route using Valhalla.",
                params=[ToolParam("origin", "string", "start place", required=True),
                        ToolParam("destination", "string", "end place", required=True),
                        ToolParam("mode", "string", "driving|walking|cycling")],
                returns="route distance, duration and turns", examples=["route from Patna Junction to Gandhi Maidan"],
                side_effects=False, handler=self._directions),
            ToolSpec(name="maps.nearby", description="Find places near another place with Photon.",
                params=[ToolParam("query", "string", "what to find", required=True),
                        ToolParam("near", "string", "near which place", required=True)],
                returns="nearby places", examples=["hospitals near Patna Junction"],
                side_effects=False, handler=self._nearby),
            ToolSpec(name="maps.save_place", description="Save a user-chosen place.",
                params=[ToolParam("name", "string", "bookmark name", required=True),
                        ToolParam("place", "string", "place", required=True)],
                returns="saved place", examples=["save Patna Junction as station"],
                side_effects=True, handler=self._save),
            ToolSpec(name="maps.get_saved_places", description="List user-saved Atlas places.",
                params=[], returns="saved places", examples=["show saved places"],
                side_effects=False, handler=self._saved),
            ToolSpec(name="maps.get_device_location", description="Read an opted-in paired phone's live location.",
                params=[], returns="current phone location", examples=["where is my phone"],
                side_effects=False, handler=self._device_location),
        ])

    @staticmethod
    def _find(query):
        places = search_places(query, 1)
        if not places:
            raise ValueError("Place not found")
        return places[0]

    def _geocode(self, place):
        try:
            found = self._find(place)
            return ToolResult.success(value=found["label"], summary=found["label"],
                                      lat=found["lat"], lng=found["lon"])
        except Exception as exc:
            return ToolResult.fail(str(exc))

    def _search(self, query):
        try:
            places = search_places(query)
            return ToolResult.success(value="\n".join(p["label"] for p in places),
                                      summary=f"{len(places)} places found", results=places)
        except Exception as exc:
            return ToolResult.fail(str(exc))

    def _directions(self, origin, destination, mode="driving"):
        try:
            start, end = self._find(origin), self._find(destination)
            best = calculate_route([start, end], mode)["routes"][0]
            summary = f"{best['distance_km']:.1f} km, about {best['duration_sec'] / 60:.0f} minutes."
            return ToolResult.success(value=summary, summary=summary, route=best,
                                      origin=start, destination=end)
        except Exception as exc:
            return ToolResult.fail(str(exc))

    def _nearby(self, query, near):
        try:
            center = self._find(near)
            places = search_places(query, lat=center["lat"], lon=center["lon"])
            return ToolResult.success(value="\n".join(p["label"] for p in places),
                                      summary=f"{len(places)} places near {near}", results=places)
        except Exception as exc:
            return ToolResult.fail(str(exc))

    def _save(self, name, place):
        try:
            found = self._find(place)
            saved = save_place(name, found)
            return ToolResult.success(value=f"Saved {name.strip()}: {found['label']}",
                                      summary="Place saved", place=saved)
        except Exception as exc:
            return ToolResult.fail(str(exc))

    def _saved(self):
        try:
            saved = get_saved_places()
            return ToolResult.success(value="\n".join(f"{key}: {place['label']}" for key, place in saved.items()),
                                      summary=f"{len(saved)} saved places", places=saved)
        except Exception as exc:
            return ToolResult.fail(str(exc))

    def _device_location(self):
        try:
            from jarvis_server import AUTH_TOKEN
            base = os.getenv("VESPER_ATLAS_URL", "http://127.0.0.1:8771").rstrip("/")
            request = urllib.request.Request(base + "/devices", headers={"X-Jarvis-Token": AUTH_TOKEN})
            with urllib.request.urlopen(request, timeout=5) as response:
                devices = json.load(response)["devices"]
            shared = [device for device in devices if device.get("location")]
            if not shared:
                return ToolResult.fail("No paired Android device is sharing location")
            device = shared[0]
            loc = device["location"]
            return ToolResult.success(value=f"{device['name']}: {loc['lat']}, {loc['lon']}",
                                      summary="Opt-in device location", device=device)
        except Exception as exc:
            return ToolResult.fail(str(exc))
