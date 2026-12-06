"""Repeated Atlas auth, device sync, routing and model handoff checks."""
import json
import struct
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

import atlas_server
import jarvis_server
import stream_server
from vesper_os.atlas import service
from vesper_os.designforge.schemas import GenerationJob, JobState
from vesper_os.designforge.storage import JobStorage


def test_photon_valhalla_adapters_and_validation():
    def provider(url, payload=None):
        if url.endswith("/route"):
            assert payload["costing"] == "pedestrian"
            return {"trip": {"summary": {"length": 2.5, "time": 900}, "legs": [{
                "shape": {"type": "LineString", "coordinates": [[85.1, 25.5], [85.2, 25.6]]},
                "maneuvers": [{"instruction": "Turn left", "length": 0.2, "time": 60}]}]}}
        return {"features": [{"geometry": {"coordinates": [85.1, 25.5]},
                              "properties": {"name": "Patna Junction", "city": "Patna", "osm_id": 123}}]}

    with patch.object(service, "_json_request", side_effect=provider):
        place = service.search_places("Patna Junction")[0]
        assert place["label"] == "Patna Junction, Patna"
        result = service.calculate_route([place, {"lat": 25.6, "lon": 85.2}], "walking")
        assert result["routes"][0]["instructions"][0]["text"] == "Turn left"
        assert result["routes"][0]["geometry"]["coordinates"][-1] == [85.2, 25.6]


def test_two_device_sync_permission_and_reconnect():
    identities = {"phone_a": {"name": "Phone A", "token": "paired-a"},
                  "phone_b": {"name": "Phone B", "token": "paired-b"}}
    sample_route = {"mode": "driving", "routes": [{"distance_km": 1.0,
                    "duration_sec": 120, "geometry": {"type": "LineString", "coordinates": []},
                    "instructions": []}]}
    atlas_server._connections.clear()
    atlas_server._locations.clear()
    atlas_server._pending_routes.clear()
    with patch.object(atlas_server, "_devices", return_value=identities), \
         patch.object(atlas_server, "calculate_route", return_value=sample_route):
        with TestClient(atlas_server.app) as client:
            assert client.get("/devices").status_code == 401
            assert client.get("/devices", headers={"X-Jarvis-Token": "paired-a"}).status_code == 403
            master = {"X-Jarvis-Token": atlas_server.AUTH_TOKEN}
            payload = {"locations": [{"lat": 25.5, "lon": 85.1}, {"lat": 25.6, "lon": 85.2}]}
            for _ in range(3):
                with client.websocket_connect("/ws", headers={"X-Jarvis-Token": "paired-a"}) as phone_a:
                    with client.websocket_connect("/ws", headers={"X-Jarvis-Token": "paired-b"}) as phone_b:
                        phone_a.send_json({"type": "location", "sharing": True, "lat": 25.5, "lon": 85.1})
                        phone_b.send_json({"type": "location", "sharing": True, "lat": 25.6, "lon": 85.2})
                        devices = client.get("/devices", headers=master).json()["devices"]
                        assert {d["id"] for d in devices if d["location"]} == {"phone_a", "phone_b"}
                        sent = client.post("/devices/phone_a/route", json=payload, headers=master)
                        assert sent.status_code == 200 and sent.json()["connected"]
                        assert phone_a.receive_json()["type"] == "route"
                        phone_a.send_json({"type": "stop_sharing"})
                        assert next(d for d in client.get("/devices", headers=master).json()["devices"]
                                    if d["id"] == "phone_a")["location"] is None
                assert all(d["location"] is None for d in client.get("/devices", headers=master).json()["devices"])
            queued = client.post("/devices/phone_b/route", json=payload, headers=master)
            assert queued.json()["queued"] and not queued.json()["connected"]
            with client.websocket_connect("/ws", headers={"X-Jarvis-Token": "paired-b"}) as phone_b:
                assert phone_b.receive_json()["type"] == "route"
            client.post("/devices/phone_a/route", json=payload, headers=master)
            assert client.get("/device/route/pending").status_code == 401
            assert client.get("/device/route/pending", headers={"X-Jarvis-Token": "paired-a"}).json()["event"]["type"] == "route"
            assert client.get("/device/route/pending", headers={"X-Jarvis-Token": "paired-a"}).json()["event"] is None


def test_model_handoff_serves_only_completed_glb(tmp_path, monkeypatch):
    monkeypatch.setenv("DESIGNFORGE_DATA_DIR", str(tmp_path))
    storage = JobStorage()
    job = GenerationJob(id="a" * 32, original_prompt="Test model")
    storage.create(job)
    storage.file(job.id, "model.glb").write_bytes(b"glTF-valid-test-payload")
    headers = {"X-Jarvis-Token": jarvis_server.AUTH_TOKEN}
    with jarvis_server.app.test_client() as client:
        for _ in range(3):
            assert client.get(f"/mobile/model/{job.id}/model.glb", headers=headers).status_code == 409
            assert client.get(f"/mobile/model/{job.id}/model.glb").status_code == 401
        job.state = JobState.completed
        job.files = {"model.glb": "model.glb"}
        storage.save(job)
        for _ in range(3):
            response = client.get(f"/mobile/model/{job.id}/model.glb", headers=headers)
            assert response.status_code == 200
            assert response.data == b"glTF-valid-test-payload"
        assert client.get("/mobile/model/../../secret/model.glb", headers=headers).status_code == 404


def test_mobile_command_and_chat_use_one_pc_bridge():
    headers = {"X-Jarvis-Token": jarvis_server.AUTH_TOKEN}
    assert stream_server.AUTH_TOKEN == jarvis_server.AUTH_TOKEN
    with patch.object(jarvis_server, "dispatch_to_shared_vesper", side_effect=lambda text: f"shared:{text}") as bridge:
        with jarvis_server.app.test_client() as client:
            for _ in range(3):
                assert client.post("/command", json={"command": "instagram agent status"}, headers=headers).json["reply"] == "shared:instagram agent status"
                assert client.post("/chat", json={"message": "hello"}, headers=headers).json["reply"] == "shared:hello"
            assert bridge.call_count == 6
    with patch.object(jarvis_server, "dispatch_to_shared_vesper", side_effect=OSError("offline")):
        with jarvis_server.app.test_client() as client:
            assert client.post("/command", json={"command": "hello"}, headers=headers).status_code == 503


def test_stream_v3_frame_and_paired_token(tmp_path, monkeypatch):
    data = stream_server.pack_stream_frame(b"\xff\xd8\xff\xd9", 42, 123456)
    magic, seq, captured, width, height, quality, length = struct.unpack("!4sQQHHBI", data[:29])
    assert (magic, seq, captured, length) == (b"JRV3", 42, 123456, 4)
    assert width > 0 and height > 0 and quality > 0
    paired = tmp_path / "data" / "flagship"
    paired.mkdir(parents=True)
    (paired / "devices.json").write_text(json.dumps({"devices": {"phone": {"token": "paired-token"}}}), encoding="utf-8")
    monkeypatch.setattr(stream_server, "__file__", str(tmp_path / "stream_server.py"))
    assert stream_server._token_ok(SimpleNamespace(headers={"X-Jarvis-Token": "paired-token"}))
    assert not stream_server._token_ok(SimpleNamespace(headers={"X-Jarvis-Token": "wrong"}))


def test_pc_voice_model_handoff_publishes_exact_job(tmp_path, monkeypatch):
    import asyncio
    import vesper_bridge

    job = GenerationJob(id="b" * 32, original_prompt="Blue robot", state=JobState.completed,
                        files={"model.glb": "model.glb"})
    monkeypatch.setattr(vesper_bridge, "ROOT", tmp_path)
    monkeypatch.setattr(vesper_bridge, "monolith_if_ready", lambda: None)
    monkeypatch.setattr(vesper_bridge.DESIGNFORGE, "list", lambda: [job])
    monkeypatch.setattr(vesper_bridge.CONTINUITY, "observe", lambda *args, **kwargs: None)
    monkeypatch.setattr(vesper_bridge, "emit", lambda *args, **kwargs: None)

    record_path = tmp_path / "runtime" / "mobile_model.json"
    for phrase in (
        "VESPER display this model on my Android screen",
        "android pe khole",
        "ise phone pe dikhao",
        "open the Blue robot model on Android",
    ):
        record_path.unlink(missing_ok=True)
        reply = vesper_bridge.VoiceSession().run_command(phrase, speak=False)
        record = json.loads(record_path.read_text("utf-8"))
        assert "Android" in reply
        assert record["job_id"] == job.id and record["event_id"] and record["published_at_ms"] > 0

    # Gemini Live direct tool call: open_model_on_android
    reply = vesper_bridge.VoiceSession()._execute_live_tool("open_model_on_android", {"query": "Blue robot"})
    assert "Android" in reply

    # Shared bridge text command (Cursor UI / Android /command)
    class Socket:
        def __init__(self): self.messages = []
        async def send(self, raw): self.messages.append(json.loads(raw))

    sock = Socket()
    asyncio.run(vesper_bridge.handle_message(sock, json.dumps({
        "type": "text", "id": "txt-1", "message": "android pe khole"
    })))
    assert sock.messages[-1]["ok"] is True
    assert "Android" in sock.messages[-1]["text"]


def test_pending_designforge_job_auto_publishes_to_android(tmp_path, monkeypatch):
    import vesper_bridge

    running = GenerationJob(id="c" * 32, original_prompt="Iron Man Mark 85", state=JobState.generating_geometry)
    completed = GenerationJob(id="c" * 32, original_prompt="Iron Man Mark 85", state=JobState.completed,
                              files={"model.glb": "model.glb"})
    monkeypatch.setattr(vesper_bridge, "ROOT", tmp_path)
    monkeypatch.setattr(vesper_bridge, "monolith_if_ready", lambda: None)
    monkeypatch.setattr(vesper_bridge.DESIGNFORGE, "list", lambda: [running])
    monkeypatch.setattr(vesper_bridge.DESIGNFORGE, "get", lambda jid: completed)
    monkeypatch.setattr(vesper_bridge.CONTINUITY, "observe", lambda *args, **kwargs: None)
    monkeypatch.setattr(vesper_bridge, "emit", lambda *args, **kwargs: None)

    reply = vesper_bridge.VoiceSession().run_command("android pe khole", speak=False)
    assert "as soon as it finishes" in reply
    assert not (tmp_path / "runtime" / "mobile_model.json").exists()

    vesper_bridge._designforge_event({"type": "designforge_progress", "job_id": running.id, "state": "completed"})
    record = json.loads((tmp_path / "runtime" / "mobile_model.json").read_text("utf-8"))
    assert record["job_id"] == running.id


def test_mobile_social_routes_structured_request_without_sending():
    headers = {"X-Jarvis-Token": jarvis_server.AUTH_TOKEN}
    with patch.object(jarvis_server, "dispatch_mobile_social",
                      return_value={"ok": True, "text": "Message queued"}) as bridge:
        with jarvis_server.app.test_client() as client:
            assert client.post("/mobile/social", json={"platform": "instagram", "action": "send",
                "contact": "@sample.user", "message": "Hello, thanks!"}, headers=headers).json["reply"] == "Message queued"
            bridge.assert_called_once_with("instagram", "send", "@sample.user", "Hello, thanks!")
            assert client.post("/mobile/social", json={"platform": "whatsapp", "action": "send",
                "contact": "Mom"}, headers=headers).status_code == 400
            assert client.post("/mobile/social", json={"platform": "whatsapp", "action": "start",
                "contact": "Mom"}).status_code == 401
    with patch.object(jarvis_server, "dispatch_mobile_social", side_effect=OSError("offline")):
        with jarvis_server.app.test_client() as client:
            assert client.post("/mobile/social", json={"platform": "whatsapp", "action": "start",
                "contact": "Mom"}, headers=headers).status_code == 503


def test_mobile_social_bridge_uses_existing_desktop_intents(monkeypatch):
    import asyncio
    import vesper_bridge

    calls = []
    class ReadyAgent:
        def is_ready(self): return True
    class Backend:
        wa = ReadyAgent()
        instagram = ReadyAgent()
        def dispatch(self, intent):
            calls.append(intent)
            return "Desktop handled the request"
    class Socket:
        def __init__(self): self.messages = []
        async def send(self, raw): self.messages.append(json.loads(raw))
    monkeypatch.setattr(vesper_bridge, "monolith", lambda: Backend())
    socket = Socket()
    for platform, action, expected in (("instagram", "send", "ig_send"),
                                       ("instagram", "start", "ig_auto_start"),
                                       ("whatsapp", "send", "wa_send"),
                                       ("whatsapp", "start", "wa_auto_start")):
        asyncio.run(vesper_bridge.handle_message(socket, json.dumps({
            "type": "mobile_social", "id": platform + action, "platform": platform,
            "action": action, "contact": "test_contact", "message": "Hello"})))
        assert calls[-1]["intent"] == expected
        assert socket.messages[-1]["ok"] is True
    assert calls[0]["message"] == "Hello"
    assert calls[1]["continuous"] is True


def test_saved_places_sync_and_delete_between_devices(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_ATLAS_DATA_DIR", str(tmp_path))
    identities = {"phone_a": {"name": "Phone A", "token": "paired-a"},
                  "phone_b": {"name": "Phone B", "token": "paired-b"}}
    with patch.object(atlas_server, "_devices", return_value=identities):
        with TestClient(atlas_server.app) as client:
            for index in range(3):
                name = f"Home {index}"
                place = {"name": "Patna", "label": "Patna, Bihar", "lat": 25.6, "lon": 85.1}
                added = client.post("/saved-places", json={"name": name, "place": place},
                                    headers={"X-Jarvis-Token": "paired-a"})
                assert added.status_code == 200
                viewed = client.get("/saved-places", headers={"X-Jarvis-Token": "paired-b"})
                assert viewed.json()["places"][name]["lat"] == 25.6
                removed = client.delete(f"/saved-places/{name}", headers={"X-Jarvis-Token": "paired-b"})
                assert removed.json()["deleted"]
                assert name not in client.get("/saved-places", headers={"X-Jarvis-Token": atlas_server.AUTH_TOKEN}).json()["places"]


def test_search_rate_limit_protects_provider():
    atlas_server._rate_buckets.clear()
    with patch.object(atlas_server, "search_places", return_value=[]):
        with TestClient(atlas_server.app) as client:
            headers = {"X-Jarvis-Token": atlas_server.AUTH_TOKEN}
            for _ in range(30):
                assert client.get("/search?q=Patna", headers=headers).status_code == 200
            assert client.get("/search?q=Patna", headers=headers).status_code == 429
    atlas_server._rate_buckets.clear()
