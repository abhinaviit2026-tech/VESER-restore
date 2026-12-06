"""Listen for Vesper's wake phrases using the local Whisper model."""

from collections import deque
import os
import queue
import re
import sys
import threading

import numpy as np
import sounddevice as sd
from dotenv import load_dotenv
from faster_whisper import WhisperModel


RATE = 16000
FRAME = 480  # 30 ms
WAKE_PHRASE = re.compile(
    r"wake up(?: (?:vesper|vespa|whisper) daddy'?s home)?"
)


def is_wake(model, samples):
    samples = np.asarray(samples, dtype=np.float32)
    peak = float(np.max(np.abs(samples)))
    if peak < 0.003:
        return False
    # Quiet microphone arrays can produce usable speech at low peak levels.
    samples = samples * min(0.65 / peak, 12.0)
    segments, _ = model.transcribe(
        samples, language="en", beam_size=3, temperature=0,
        condition_on_previous_text=False, without_timestamps=True,
    )
    text = " ".join(segment.text for segment in segments)
    normalized = " ".join(re.findall(r"[a-z]+(?:'[a-z]+)?", text.lower().replace("’", "'")))
    return WAKE_PHRASE.fullmatch(normalized) is not None


def listen(model, stopped):
    audio_frames = queue.Queue(maxsize=100)

    def receive(indata, frame_count, time_info, status):
        if audio_frames.full():
            try:
                audio_frames.get_nowait()
            except queue.Empty:
                pass
        audio_frames.put_nowait(indata[:, 0].copy())

    device = os.environ.get("VESPER_MIC_DEVICE", "").strip() or None
    pre_roll = deque(maxlen=10)
    utterance = None
    quiet_frames = consecutive_loud = 0
    with sd.InputStream(device=device, samplerate=RATE, channels=1,
                        dtype="float32", blocksize=FRAME, callback=receive):
        print("ready", flush=True)
        while not stopped.is_set():
            try:
                frame = audio_frames.get(timeout=0.5)
            except queue.Empty:
                continue
            loud = float(np.sqrt(np.mean(frame * frame))) > 0.0025
            if utterance is None:
                pre_roll.append(frame)
                consecutive_loud = consecutive_loud + 1 if loud else 0
                if consecutive_loud >= 2:
                    utterance = list(pre_roll)
                    pre_roll.clear()
                    quiet_frames = 0
                continue

            utterance.append(frame)
            quiet_frames = 0 if loud else quiet_frames + 1
            if quiet_frames < 15 and len(utterance) < 165:
                continue
            if len(utterance) < 165 and is_wake(model, np.concatenate(utterance)):
                print("wake", flush=True)
            utterance = None
            consecutive_loud = 0


if __name__ == "__main__":
    model = WhisperModel("tiny.en", device="cpu", compute_type="int8",
                         cpu_threads=2, local_files_only=True)
    if len(sys.argv) == 2:
        from faster_whisper.audio import decode_audio

        if is_wake(model, decode_audio(sys.argv[1], sampling_rate=RATE)):
            print("wake", flush=True)
    else:
        load_dotenv()
        stopped = threading.Event()

        def wait_for_launcher():
            sys.stdin.buffer.read()
            stopped.set()

        threading.Thread(target=wait_for_launcher, daemon=True).start()
        listen(model, stopped)
