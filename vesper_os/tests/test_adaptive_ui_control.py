from adaptive_ui_control import AdaptiveUIController


def test_game_issue_offers_safe_optimization(monkeypatch):
    controller = AdaptiveUIController()
    monkeypatch.setattr(controller, "_active_window", lambda: "Cyberpunk 2077")
    reply = controller.maybe_handle("bhai game glitch aur fps drop kar rha hai")
    assert "Cyberpunk 2077" in reply
    assert "Fix karu?" in reply


def test_confirmation_builds_vision_mission(monkeypatch):
    controller = AdaptiveUIController()
    monkeypatch.setattr(controller, "_active_window", lambda: "Test Game")
    monkeypatch.setattr(controller, "_gaming_specs", lambda: {
        "gpu": "RTX 3050", "vram_mb": 4096, "ram_gb": 16, "resolution": "1920x1080"
    })
    monkeypatch.setattr(controller, "_search_snippets", lambda query: "Use medium shadows.")
    controller.maybe_handle("game lag kar rha hai")
    mission = controller.maybe_handle("haan fix karo")
    assert mission.startswith("VISION_MISSION:")
    assert "RTX 3050" in mission
    assert "Never click purchase" in mission
    assert "Use medium shadows" in mission


def test_confirmation_without_pending_does_nothing():
    assert AdaptiveUIController().maybe_handle("haan fix karo") is None
