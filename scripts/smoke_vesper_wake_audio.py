"""Exercise wake replay audio for each renderer against the local Vesper UI."""

from playwright.sync_api import sync_playwright


def check_audio(browser, voice: str, clip: str) -> None:
    context = browser.new_context(viewport={"width": 800, "height": 550})
    try:
        page = context.new_page()
        page.add_init_script(f"""
            localStorage.setItem('vesper.voiceOutput', '{voice}');
            window.wakeAudioTest = {{ playing: [], ended: [], acknowledged: [] }};
            window.EventSource = class {{
                constructor() {{ window.replayWake = id => this.onmessage({{data: JSON.stringify(id)}}); }}
                close() {{}}
            }};
            document.addEventListener('play', event => {{
                if (event.target.id === 'vesper-startup-audio') {{
                    wakeAudioTest.playing.push({{ time: performance.now(), source: event.target.src }});
                }}
            }}, true);
            document.addEventListener('ended', event => {{
                if (event.target.id === 'vesper-startup-audio') wakeAudioTest.ended.push(performance.now());
            }}, true);
        """)
        page.route_web_socket("ws://127.0.0.1:8765", lambda route: None)

        def acknowledge(route):
            page.evaluate(
                "id => wakeAudioTest.acknowledged.push({ id, time: performance.now() })",
                route.request.url.split("id=")[-1],
            )
            route.fulfill(status=204)

        page.route("**/__vesper/wake?id=*", acknowledge)
        page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded", timeout=30000)
        page.get_by_role("toolbar", name="Application dock").wait_for(timeout=50000)
        page.wait_for_function("wakeAudioTest.ended.length === 1", timeout=20000)
        assert clip in page.evaluate("wakeAudioTest.playing[0].source")

        for index in range(2):
            token = f"{voice}-wake-{index}"
            page.evaluate("id => replayWake(id)", token)
            page.wait_for_function(
                "id => wakeAudioTest.acknowledged.some(entry => entry.id === id)",
                arg=token,
                timeout=33000,
            )
            timing = page.evaluate("wakeAudioTest")
            assert len(timing["playing"]) == len(timing["ended"]) == index + 2, timing
            latest = timing["playing"][-1]
            assert clip in latest["source"], latest
            assert latest["time"] < timing["ended"][-1] <= timing["acknowledged"][-1]["time"], timing
            if voice == "gemini":
                started_at = page.frame_locator(".nexia-frame").locator("#introProgress").evaluate(
                    "element => window.NexiaVoice.introStartedAt"
                )
                delay = page.evaluate("performance.timeOrigin") + latest["time"] - started_at
                assert 1150 <= delay <= 2500, delay
                print(f"Nexia wake {index + 1} audio began {delay:.0f}ms after the first frame", flush=True)
        print(f"{voice}: startup WAV played on cold start and both wake replays", flush=True)
    finally:
        context.close()


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            channel="chrome",
            headless=True,
            args=["--autoplay-policy=no-user-gesture-required", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
        )
        try:
            check_audio(browser, "gemini", "voice-of-ui.wav")
            check_audio(browser, "fish", "vesper-male.wav")
        finally:
            browser.close()
