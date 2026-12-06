import vesper_live


class FakeAudio:
    def __init__(self, devices, default=0):
        self.devices, self.default = devices, default

    def get_device_count(self): return len(self.devices)
    def get_device_info_by_index(self, index): return self.devices[index]
    def get_default_input_device_info(self): return self.devices[self.default]


def device(index, name, rate=44100, inputs=1, host=0):
    return {"index": index, "name": name, "defaultSampleRate": rate,
            "maxInputChannels": inputs, "maxOutputChannels": 0, "hostApi": host}


def test_auto_prefers_earbud_over_laptop_and_soundbar():
    audio = FakeAudio([device(0, "Microphone Array"), device(1, "Headset Hands-Free (Rishu)", 8000),
                       device(2, "Headset Hands-Free (Soundbar)", 8000)])
    assert vesper_live.select_input_device(audio=audio)["index"] == 1


def test_explicit_name_and_index_override_auto_selection():
    audio = FakeAudio([device(0, "Microphone Array"), device(1, "AirPods Hands-Free", 8000)])
    assert vesper_live.select_input_device("microphone array", audio)["index"] == 0
    assert vesper_live.select_input_device("1", audio)["name"] == "AirPods Hands-Free"


def test_resamples_bluetooth_pcm_to_gemini_rate():
    source = (b"\x01\x00" * 800)
    output = vesper_live._resample_for_gemini(source, 8000)
    assert len(output) > len(source)


def test_orb_startup_prompt_requires_spoken_greeting_after_connection():
    prompt = vesper_live._build_startup_prompt({
        "owner": "Abhinav", "trigger": "orb click"
    })
    assert "connection is now ready" in prompt
    assert "orb click" in prompt
    assert "MUST speak now" in prompt
    assert "do not call a tool" in prompt


def test_startup_prompt_includes_verified_update_after_greeting():
    prompt = vesper_live._build_startup_prompt({
        "announcement": "Continuous typing is available."
    })
    assert "After the greeting" in prompt
    assert "Continuous typing is available." in prompt
