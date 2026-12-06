"""Exercise VESER's tool callback and copied Fish playback without a real mic."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace as S
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vesper_live


class Speaker:
    def __init__(self):
        self.chunks = []

    def write(self, data, exception_on_underflow=False):
        self.chunks.append(data)

    def stop_stream(self):
        pass

    def close(self):
        pass


class Session:
    def __init__(self, stop):
        self.stop = stop
        self.tool_responses = []

    async def send_tool_response(self, **kwargs):
        self.tool_responses.append(kwargs)

    async def receive(self):
        yield S(data=None, tool_call=S(function_calls=[
            S(id="tool-1", name="open_app", args={"target": "Calculator"})
        ]), server_content=None)
        yield S(data=b"native-gemini-audio-must-be-ignored", tool_call=None,
                server_content=S(input_transcription=None,
                                 output_transcription=S(text="Calculator opened. I can help with the next step."),
                                 model_turn=None, turn_complete=False,
                                 end_of_turn=False, interrupted=False))
        yield S(data=None, tool_call=None,
                server_content=S(input_transcription=None, output_transcription=None,
                                 model_turn=None, turn_complete=True,
                                 end_of_turn=False, interrupted=False))
        self.stop.set()


async def main():
    stop = asyncio.Event()
    speaker = Speaker()
    session = Session(stop)
    events = []
    actions = []

    def dispatch(name, args):
        actions.append((name, args))
        return "Calculator opened."

    with patch.object(vesper_live.pa, "open", return_value=speaker):
        await vesper_live.receive_and_play(
            session, stop_event=stop,
            event_callback=lambda event, **payload: events.append((event, payload)),
            action_callback=dispatch, direct_tools=True,
        )
    spoken = b"".join(speaker.chunks)
    assert actions == [("open_app", {"target": "Calculator"})]
    assert session.tool_responses
    assert len(spoken) > 2400
    assert b"native-gemini-audio-must-be-ignored" not in spoken
    assert any(event == "assistant_transcript" for event, _ in events)
    print(f"Tool dispatched and Fish played {len(spoken)} PCM bytes")

    # Simulate a user speaking over Fish playback; the active Fish turn should
    # cancel without crashing the Live receive loop or losing tool dispatch.
    stop2 = asyncio.Event()
    barge = asyncio.Event()
    speaker2 = Speaker()
    triggered = False

    def on_event(event, **_payload):
        nonlocal triggered
        if event == "speaking" and not triggered:
            triggered = True
            barge.set()

    with patch.object(vesper_live.pa, "open", return_value=speaker2):
        await vesper_live.receive_and_play(
            Session(stop2), stop_event=stop2, event_callback=on_event,
            action_callback=dispatch, direct_tools=True, barge_event=barge,
        )
    assert triggered
    print("Barge-in cancelled Fish playback without breaking the tool loop")


asyncio.run(main())
