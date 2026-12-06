import queue
import threading
from types import SimpleNamespace

import vesper


def test_new_voice_intents_stay_in_vesper_parser():
    parser = vesper.IntentParser()
    cases = {
        "whatsapp pe Rishuu ko video call karo": "wa_call",
        "whatsapp video call accept karo": "wa_accept_call",
        "whatsapp pe Rishuu ke purane messages padho": "wa_read",
        "whatsapp pe Rishuu se mere style mein baat karo": "wa_auto_start",
        "whatsapp pe Rishuu se tum baat karo kuch der": "wa_auto_start",
        "whatsapp pe Aditya se tum mere style mein baat karo jab tak main stop na bolun": "wa_auto_start",
        "whatsapp auto reply band karo": "wa_auto_stop",
        "instagram pe Rishuu ko dm bhejo hello bro": "ig_send",
        "instagram pe Rishuu ke old messages read": "ig_read",
        "instagram pe Rishuu se mere style mein chat karo": "ig_auto_start",
        "instagram auto reply band karo": "ig_auto_stop",
        "screen pe dekh ke submit button pe click kar": "vision_click",
        "downloads ka status check karo": "download_status",
        "copy report.pdf": "file_copy",
        "paste it to downloads": "file_paste",
        "compare prices of sony headphones on amazon flipkart": "shop_find",
        "mumma two finger mode": "split_screen",
        "open chatgpt and youtube side by side": "split_screen",
        "right side me jo aur gaane ke options hain unme se apni choice se click kar": "yt_pick_recommendation",
        "next apni choice se right side wale gaano me se chalao": "yt_pick_recommendation",
    }
    for command, expected in cases.items():
        assert parser.parse(command)["intent"] == expected, command

    click = parser.parse("screen pe dekh ke submit button pe click kar")
    assert click["element_description"] == "submit button"
    recommendation = parser.parse(
        "screen dekh ke right side ke recommended songs me se best wale pe click kar")
    assert recommendation == {"intent": "yt_pick_recommendation"}
    timed_chat = parser.parse("whatsapp pe Rishuu se tum baat karo kuch der")
    assert timed_chat["contact"] == "Rishuu"
    assert timed_chat["duration_minutes"] == 10
    explicit_chat = parser.parse("instagram pe Rishuu se chat karo 2 hours")
    assert explicit_chat["duration_minutes"] == 120
    shopping = parser.parse("compare prices of sony headphones on amazon flipkart")
    assert shopping["query"] == "sony headphones"
    mumma = parser.parse("mumma three finger mode")
    assert mumma["left"] == "https://gemini.google.com"
    assert mumma["right"] == "https://www.instagram.com"


def test_file_copy_then_paste_reuses_staged_file(tmp_path):
    source = tmp_path / "report.txt"
    source.write_text("vesper", encoding="utf-8")
    destination = tmp_path / "archive"
    destination.mkdir()

    ctrl = vesper.SystemController.__new__(vesper.SystemController)
    ctrl._file_clipboard = None
    ctrl.roaster = SimpleNamespace(roast=lambda message: message)

    staged = ctrl.file_copy(str(source))
    pasted = ctrl.file_paste(str(destination))
    assert "ready" in staged
    assert "Copied" in pasted
    assert (destination / source.name).read_text(encoding="utf-8") == "vesper"


def test_whatsapp_reads_seen_history_and_instagram_sends_via_verified_chat(monkeypatch):
    wa = vesper.WhatsAppAgent.__new__(vesper.WhatsAppAgent)
    wa._driver_lock = threading.RLock()
    wa.open_chat = lambda contact: contact == "Rishuu"
    wa.driver = SimpleNamespace(execute_script=lambda _script: [
        {"direction": "in", "text": "old seen message", "meta": "[10:00] Rishuu:"},
        {"direction": "out", "text": "old reply", "meta": "[10:01] You:"},
    ])
    history = wa.read_messages("Rishuu", 2)
    assert "old seen message" in history
    assert "old reply" in history

    sent = []

    class Box:
        def click(self):
            pass

        def send_keys(self, value):
            sent.append(value)

    ig = vesper.InstagramAgent.__new__(vesper.InstagramAgent)
    ig._driver_lock = threading.RLock()
    ig.driver = object()
    ig.open_chat = lambda contact: contact == "Rishuu"
    monkeypatch.setattr(vesper, "_fel", lambda *_args, **_kwargs: Box())
    monkeypatch.setattr(vesper.time, "sleep", lambda _seconds: None)
    assert ig.send_message("Rishuu", "hello bro")
    assert "hello bro" in sent


def test_social_auto_reply_requires_whitelist_and_stops_cleanly(monkeypatch):
    started = []

    class FakeThread:
        def __init__(self, **_kwargs):
            self.alive = False

        def start(self):
            self.alive = True
            started.append(True)

        def is_alive(self):
            return self.alive

    monkeypatch.setitem(vesper.CONFIG, "SOCIAL_WHITELIST", ["Rishuu"])
    monkeypatch.setattr(vesper.threading, "Thread", FakeThread)

    wa = vesper.WhatsAppAgent.__new__(vesper.WhatsAppAgent)
    wa._auto_contacts = set()
    wa._auto_stop = threading.Event()
    wa._auto_thread = None
    wa._driver_lock = threading.RLock()
    wa._header_name = lambda: "Rishuu"
    wa._process_chat = lambda _contact: True
    wa.is_ready = lambda: True
    wa.open_chat = lambda _contact: True
    ok, detail = wa.start_auto_reply("Unknown")
    assert not ok and "whitelist" in detail
    ok, detail = wa.start_auto_reply("Rishuu")
    assert ok and "active" in detail and "latest message" in detail and started
    assert "Rishuu" in wa.stop_auto_reply("Rishuu")
    assert wa._auto_stop.is_set()

    ig = vesper.InstagramAgent.__new__(vesper.InstagramAgent)
    ig._auto_contacts = set()
    ig._auto_stop = threading.Event()
    ig._auto_thread = None
    ig.open_chat = lambda _contact: True
    ok, detail = ig.start_auto_reply("Rishuu")
    assert ok and "active" in detail
    assert "stopped" in ig.stop_auto_reply()


def test_social_session_waits_records_exchange_and_reports_to_ui(monkeypatch):
    monkeypatch.setitem(vesper.CONFIG, "SOCIAL_WHITELIST", ["Rishuu"])
    events = []
    replies = []
    brain = SimpleNamespace(
        _recent_transcript=lambda: "User: kya scene hai bhai",
        chat=lambda _prompt: "[confident] bas badhiya bhai, tu bata",
    )
    wa = vesper.WhatsAppAgent.__new__(vesper.WhatsAppAgent)
    wa.brain = brain
    wa._replied = {}
    wa._auto_contacts = {"rishuu"}
    wa._setup_social_sessions("WhatsApp")
    wa.set_social_event_callback(lambda event_type, payload: events.append(
        {"type": event_type, **payload}))
    wa._last_incoming = lambda: "aur bhai kya haal"
    wa._send = lambda reply: replies.append(reply) or True

    wa._begin_social_session("Rishuu", 10)
    wa._process_chat("Rishuu")
    summary = wa._finish_social_sessions("Rishuu", "completed")

    assert replies == ["bas badhiya bhai, tu bata"]
    assert [event["status"] for event in events] == ["waiting", "replied", "completed"]
    assert events[-1]["exchange_count"] == 1
    assert events[-1]["exchanges"][0]["incoming"] == "aur bhai kya haal"
    assert "1 message exchange" in summary


def test_whatsapp_latest_dom_reads_incoming_from_message_metadata():
    class Driver:
        def execute_script(self, _script, sender):
            assert sender == "aditya"
            return "Suno n"

    wa = vesper.WhatsAppAgent.__new__(vesper.WhatsAppAgent)
    wa.driver = Driver()
    wa._header_name = lambda: "Aditya"
    assert wa._last_incoming() == "Suno n"


def test_whatsapp_does_not_reanswer_when_latest_row_is_owners_reply():
    class Driver:
        def execute_script(self, _script, sender):
            assert sender == "aditya"
            return ""

    wa = vesper.WhatsAppAgent.__new__(vesper.WhatsAppAgent)
    wa.driver = Driver()
    wa._header_name = lambda: "Aditya"
    assert wa._last_incoming() is None


def test_social_reply_cleaner_removes_internal_status_and_tone_labels():
    raw = ('WhatsApp auto-reply active hai, Sir. Aditya ko reply gaya: '
           '[confident] "Haan, dekh raha hoon. Kya plan hai?" [chuckles]')
    assert vesper.SocialConversationSessions._clean_social_reply(raw) == (
        "Haan, dekh raha hoon. Kya plan hai?")


def test_whatsapp_fast_live_reply_uses_seen_history(monkeypatch):
    monkeypatch.setitem(vesper.CONFIG, "SOCIAL_WHITELIST", ["Aditya"])
    prompts = []

    class Gemini:
        def social_live_reply(self, key, prompt):
            prompts.append((key, prompt))
            return "[casual] hn gta online"

    brain = SimpleNamespace(
        gemini=Gemini(),
        chat=lambda _prompt: (_ for _ in ()).throw(AssertionError("slow path used")),
    )
    wa = vesper.WhatsAppAgent.__new__(vesper.WhatsAppAgent)
    wa.brain = brain
    wa._replied = {}
    wa._auto_contacts = {"aditya"}
    wa._setup_social_sessions("WhatsApp")
    wa._begin_social_session(
        "Aditya", chat_context="Aditya: kal game khelega?\nYou: hn dekhte h")
    wa._last_incoming = lambda: "gta online?"
    sent = []
    wa._send = lambda text: sent.append(text) or True

    assert wa._process_chat("Aditya")
    assert sent == ["hn gta online"]
    assert prompts[0][0] == "whatsapp:aditya"
    assert "kal game khelega" in prompts[0][1]


def test_whatsapp_loaded_context_includes_already_seen_messages():
    wa = vesper.WhatsAppAgent.__new__(vesper.WhatsAppAgent)
    wa.driver = SimpleNamespace(execute_script=lambda _script, _limit: [
        {"meta": "[8:55 pm] Aditya: ", "text": "kal game khelega?"},
        {"meta": "[8:56 pm] Rishu: ", "text": "hn dekhte h"},
    ])
    context = wa._recent_chat_context("Aditya")
    assert "Aditya: kal game khelega?" in context
    assert "You: hn dekhte h" in context


def test_whatsapp_fast_compose_uses_current_test_id(monkeypatch):
    keys = []

    class Box:
        def is_displayed(self): return True
        def is_enabled(self): return True
        def click(self): pass
        def send_keys(self, value): keys.append(value)

    wa = vesper.WhatsAppAgent.__new__(vesper.WhatsAppAgent)
    wa.driver = SimpleNamespace(find_elements=lambda by, selector: [Box()])
    monkeypatch.setattr(vesper.time, "sleep", lambda _seconds: None)
    assert wa._send("hn bol")
    assert keys[0] == "hn bol"
    assert keys[1] == vesper.Keys.ENTER


def test_vision_click_uses_fresh_coords_and_refuses_focus_change(monkeypatch):
    clicked = []
    fake_auto = SimpleNamespace(
        moveTo=lambda x, y, duration=0: clicked.append(("move", x, y)),
        click=lambda: clicked.append(("click",)),
    )
    monkeypatch.setattr(vesper, "PYAUTO_OK", True)
    monkeypatch.setattr(vesper, "pyautogui", fake_auto)
    ctrl = vesper.SystemController.__new__(vesper.SystemController)
    windows = iter(["Browser", "Browser"])
    ctrl.active_window = lambda: next(windows)
    gemini = SimpleNamespace(find_element_coords=lambda _description: (420, 240))

    result = ctrl.vision_click("submit", gemini)
    assert "click kiya" in result
    assert clicked[-1] == ("click",)

    clicked.clear()
    windows = iter(["Browser", "Explorer"])
    ctrl.active_window = lambda: next(windows)
    result = ctrl.vision_click("submit", gemini)
    assert "did not click" in result
    assert not clicked


def test_youtube_recommendation_uses_screen_context_but_clicks_verified_music_card():
    class Link:
        def __init__(self, driver, title, video_id):
            self.driver = driver
            self.title = title
            self.video_id = video_id
            self.text = title

        def get_attribute(self, name):
            if name == "title":
                return self.title
            if name == "href":
                return f"https://www.youtube.com/watch?v={self.video_id}"
            return ""

        def click(self):
            self.driver.current_url = f"https://www.youtube.com/watch?v={self.video_id}"

    class Channel:
        def __init__(self, text):
            self.text = text

    class Card:
        def __init__(self, driver, title, channel, video_id):
            self.title = Link(driver, title, video_id)
            self.thumb = Link(driver, title, video_id)
            self.channel = Channel(channel)

        def is_displayed(self):
            return True

        def find_element(self, _by, selector):
            if selector == "a#video-title":
                return self.title
            if selector == "a#thumbnail":
                return self.thumb
            return self.channel

    class Driver:
        def __init__(self):
            self.current_url = "https://www.youtube.com/watch?v=current00000"
            self.cards = [
                Card(self, "India's Got Latent Review", "Comedy TV", "aaaaaaaaaaa"),
                Card(self, "Best of Aashiqui 2 Songs", "T-Series", "bbbbbbbbbbb"),
                Card(self, "Tujh Mein Rab Dikhta Hai Official Song", "YRF", "ccccccccccc"),
            ]

        def find_elements(self, _by, selector):
            return [] if "yt-lockup-view-model" in selector else self.cards

        def execute_script(self, script, *_args):
            if "getVideoData" in script:
                return self.current_url.rsplit("=", 1)[-1]
            return None

    driver = Driver()
    ctrl = vesper.SystemController.__new__(vesper.SystemController)
    ctrl._search_driver = driver
    gemini = SimpleNamespace(
        analyze_screen=lambda _prompt: "Tum Hi Ho is playing; music cards are on the right.",
        quick_answer=lambda _prompt: "2",
    )

    result = ctrl.youtube_pick_recommendation(gemini)

    assert "Tujh Mein Rab Dikhta Hai" in result
    assert driver.current_url.endswith("ccccccccccc")


def test_mumma_web_pair_launches_both_windows_concurrently(monkeypatch):
    barrier = threading.Barrier(2)
    launched = []

    class Process:
        @staticmethod
        def poll():
            return None

    def fake_popen(args, **_kwargs):
        launched.append(args[-1])
        barrier.wait(timeout=2)
        return Process()

    ctrl = vesper.SystemController.__new__(vesper.SystemController)
    ctrl._primary_work_area = lambda: (0, 0, 1920, 1080)
    monkeypatch.setattr(vesper, "GW_OK", False)
    monkeypatch.setattr(vesper.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(vesper.Path, "is_file", lambda _path: True)
    monkeypatch.setattr(vesper.Path, "mkdir", lambda *_args, **_kwargs: None)

    result = ctrl.open_web_split("https://chatgpt.com", "https://www.youtube.com")
    assert "started together" in result
    assert sorted(launched) == ["https://chatgpt.com", "https://www.youtube.com"]


class FakeShopDriver:
    def __init__(self):
        self.urls = []

    def get(self, url):
        self.urls.append(url)

    def execute_script(self, _script):
        return None

    def get_screenshot_as_base64(self):
        return "ZmFrZQ=="


def test_shop_compare_emits_structured_side_panel_event(monkeypatch):
    driver = FakeShopDriver()
    ctrl = vesper.SystemController.__new__(vesper.SystemController)
    ctrl.tts = SimpleNamespace(speak=lambda _text: None)
    ctrl._output_events = queue.Queue()
    ctrl._last_search_platform = ""
    ctrl._ensure_search_driver = lambda: driver
    gemini = SimpleNamespace(
        _ready=True,
        analyze_image_b64=lambda *_args, **_kwargs: (
            '[{"name":"Headphones","price":1999,"rating":4.4}]'
        ),
        quick_answer=lambda _prompt: "Flipkart has the best visible value at ₹1,999.",
    )
    monkeypatch.setattr(vesper.time, "sleep", lambda _seconds: None)

    reply = ctrl.shop_compare("sony headphones", gemini, ["amazon", "flipkart"])
    event = ctrl.consume_output_event()
    assert "best visible value" in reply
    assert event["type"] == "shop_comparison"
    assert event["query"] == "sony headphones"
    assert len(event["products"]) == 2
    assert event["cheapest"]["price"] == 1999


def test_personalized_shop_prompt_and_follow_up_are_deterministic():
    parser = vesper.IntentParser()

    first = parser.parse("less price m top sundr saree dikhao")
    assert first["intent"] == "shop_find"
    assert "saree" in first["query"]
    assert "beautiful" in first["query"]

    follow_up = parser.parse("nhi koi aor achhe choice dikhao")
    assert follow_up == {
        "intent": "shop_refine",
        "feedback": "nhi koi aor achhe choice dikhao",
    }


def test_shop_ranking_balances_low_price_premium_material_and_profile():
    ctrl = vesper.SystemController.__new__(vesper.SystemController)
    products = [
        {
            "platform": "amazon",
            "name": "Banarasi Silk Maroon Saree",
            "price": 1499,
            "rating": 4.6,
            "material": "silk",
            "color": "maroon",
        },
        {
            "platform": "flipkart",
            "name": "Basic Synthetic Saree",
            "price": 799,
            "rating": 3.5,
            "material": "synthetic",
            "color": "blue",
        },
    ]
    profile = {
        "budget_max": 1800,
        "colors": ["maroon"],
        "materials": ["silk"],
        "styles": [],
    }

    ranked = ctrl._rank_shop_products(products, profile)
    assert ranked[0]["name"] == "Banarasi Silk Maroon Saree"
    assert ranked[0]["match_score"] > ranked[1]["match_score"]
    assert "within budget" in ranked[0]["match_reason"]
    assert ranked[0]["id"]


def test_engine_forwards_backend_ui_event_without_creating_feature_logic():
    expected = {"type": "shop_comparison", "query": "phone"}
    backend = SimpleNamespace(
        _turn_lock=__import__("threading").RLock(),
        _handle_text_command=lambda _message, speak=True: "Compared.",
        ctrl=SimpleNamespace(consume_output_event=lambda: expected),
        failure_ledger=SimpleNamespace(record_exception=lambda *_args: None),
    )
    engine = vesper.VesperEngine.__new__(vesper.VesperEngine)
    engine.backend = backend
    result = engine.process_text("compare phones", speak=False)
    assert result == {"text": "Compared.", "status": "completed", "ui_event": expected}
