"""Voice output choices for the Gemini Live conversation."""

DEFAULT_VOICE_OUTPUT = "fish"
VOICE_OUTPUTS = ("gemini", "sapi", DEFAULT_VOICE_OUTPUT)
GEMINI_VOICE = "Aoede"
WORK_QUEUED = "Background work queued."


def synthesize_sapi_pcm(text: str) -> bytes:
    """Render the Windows default SAPI voice as 24 kHz, 16-bit mono PCM."""
    import pythoncom
    from win32com.client import Dispatch

    pythoncom.CoInitialize()
    try:
        stream = Dispatch("SAPI.SpMemoryStream")
        stream.Format.Type = 26  # SAFT24kHz16BitMono
        voice = Dispatch("SAPI.SpVoice")
        voice.AudioOutputStream = stream
        voice.Speak(text, 16)  # SVSFIsNotXML
        return bytes(stream.GetData())
    finally:
        pythoncom.CoUninitialize()
