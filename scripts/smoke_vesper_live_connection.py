"""Check that Vesper's .gemini-key can open its configured voice model."""

import asyncio
import sys
from pathlib import Path

from google.genai import types

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vesper_live import SYSTEM_PROMPT, VOICE_MODEL, _authorization_error
from vesper_live_client import create_live_client


async def main():
    config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=types.Content(parts=[types.Part(text=SYSTEM_PROMPT)]),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        tools=[types.Tool(function_declarations=[types.FunctionDeclaration(
            name="voice_smoke", description="Return a short test result.",
            behavior=types.Behavior.BLOCKING if VOICE_MODEL.removeprefix("models/") == "gemini-3.8-live" else None,
            parameters_json_schema={"type": "object", "properties": {}},
        )])],
    )
    answer = []
    async with (
        create_live_client().aio as client,
        client.live.connect(model=VOICE_MODEL, config=config) as session,
    ):
        print("Gemini Live setupComplete received.", flush=True)
        await session.send_client_content(
            turns=types.Content(role="user", parts=[types.Part(text="Say hello in English in one short sentence.")]),
            turn_complete=True,
        )
        async def receive():
            async for response in session.receive():
                for call in getattr(getattr(response, "tool_call", None), "function_calls", []) or []:
                    await session.send_tool_response(function_responses=types.FunctionResponse(
                        id=call.id, name=call.name, response={"result": "Ready"}))
                content = response.server_content
                if content and getattr(content, "output_transcription", None):
                    answer.append(content.output_transcription.text or "")
                if content and getattr(content, "turn_complete", False):
                    return
        await asyncio.wait_for(receive(), timeout=30)
    if not "".join(answer).strip():
        raise RuntimeError("Live returned no answer transcription")
    print("Python Gemini Live answered:", "".join(answer).strip())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        raise SystemExit(_authorization_error(exc) or f"Gemini Live smoke test failed ({type(exc).__name__}).")
