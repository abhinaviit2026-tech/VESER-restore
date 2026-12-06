import threading
from types import SimpleNamespace

import vesper


class FakeControl:
    def __init__(self, name):
        self.name = name
        self.clicked = False

    def is_visible(self):
        return True

    def window_text(self):
        return self.name

    def invoke(self):
        self.clicked = True


class FakeRoot:
    def __init__(self, buttons=(), texts=()):
        self.controls = {
            "Button": list(buttons),
            "Text": list(texts),
        }

    def descendants(self, control_type=None):
        return self.controls.get(control_type, [])


def agent():
    value = vesper.WhatsAppAgent.__new__(vesper.WhatsAppAgent)
    value.driver = None
    value._driver_lock = threading.RLock()
    return value


def test_voice_call_uses_native_verified_chat_and_never_whatsapp_web(monkeypatch):
    value = agent()
    monkeypatch.setitem(vesper.CONFIG, "SOCIAL_WHITELIST", ["Rishu"])
    calls = []
    value._desktop_action = lambda action, **kwargs: (
        calls.append((action, kwargs)) or {"ok": True, "detail": "installed app ringing"}
    )
    value.open_chat = lambda _contact: (_ for _ in ()).throw(
        AssertionError("WhatsApp Web must not be used for calls"))

    ok, detail = value.start_call("Rishu", video=False)

    assert ok and "ringing" in detail
    assert calls == [("call", {"contact": "Rishu", "video": False})]


def test_video_call_fails_when_native_contact_header_cannot_be_verified(monkeypatch):
    value = agent()
    monkeypatch.setitem(vesper.CONFIG, "SOCIAL_WHITELIST", ["Unknown"])
    value._desktop_action = lambda *_args, **_kwargs: {
        "ok": False, "detail": "exact header verify nahi hua"}

    ok, detail = value.start_call("Unknown", video=True)

    assert not ok
    assert "verify" in detail


def test_accept_call_clicks_only_when_one_whitelisted_caller_is_visible(monkeypatch):
    value = agent()
    monkeypatch.setitem(vesper.CONFIG, "SOCIAL_WHITELIST", ["Rishu"])
    monkeypatch.setitem(vesper.CONFIG, "WA_WHITELIST", [])
    calls = []
    value._desktop_action = lambda action, **kwargs: (
        calls.append((action, kwargs)) or {"ok": True, "detail": "Accepted from Rishu"}
    )

    ok, detail = value.accept_call(video=True)

    assert ok
    assert "Rishu" in detail
    assert calls == [("accept", {"video": True, "allowed": ["Rishu"]})]


def test_calls_refuse_non_whitelisted_contacts_without_clicking(monkeypatch):
    value = agent()
    monkeypatch.setitem(vesper.CONFIG, "SOCIAL_WHITELIST", ["Mumma"])
    monkeypatch.setitem(vesper.CONFIG, "WA_WHITELIST", [])
    calls = []
    value._desktop_action = lambda *args, **kwargs: calls.append((args, kwargs))

    ok, detail = value.start_call("Unknown", video=False)

    assert not ok and "whitelist" in detail
    assert not calls


def test_dispatcher_does_not_initialise_whatsapp_web_for_native_call():
    backend = vesper.vesper.__new__(vesper.vesper)
    backend.wa = SimpleNamespace(
        init=lambda: (_ for _ in ()).throw(
            AssertionError("dispatcher must not initialise WhatsApp Web")),
        is_ready=lambda: False,
        start_call=lambda contact, video: (True, f"native:{contact}:{video}"),
    )

    result = backend.dispatch({"intent": "wa_call", "contact": "Aditya", "video": True})

    assert result == "native:Aditya:True"
