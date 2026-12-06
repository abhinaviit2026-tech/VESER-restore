# VESPER voice UI

Local voice assistant prototype: Gemini 3.1 Flash Live listens and generates the answer. Fish Audio speaks the Live model's streamed output transcription with the supplied voice model ID. Natural clauses are sent to Fish as they arrive. Speaking over playback cancels the current answer and audio.

## Run

1. Install Node.js 20 or newer.
2. Run `npm install` and then `npm start` in this folder.
3. Open `http://localhost:3000` in Chrome. With a configured `.env`, the key boxes can stay blank. You can enter different keys or a voice ID in those boxes for a single session.
4. Click **Initialize**, grant microphone access, and speak. You can also type a command.

Saved credentials live in the ignored local `.env` file and are loaded into server memory at startup. The server is bound to `127.0.0.1`. Browser-entered overrides are sent through the local WebSocket for that session and are not saved. `GET /health` reports only whether credentials are configured, never their values.

## Notes

- `GEMINI_LIVE_MODEL`, `FISH_MODEL`, and `PORT` can override defaults as process environment variables. Fish defaults to `s2.1-pro-free`; set `FISH_MODEL=s2.1-pro` when the account has paid TTS credit.
- Fish Audio's live WebSocket receives each completed natural clause plus a flush event. Its 24 kHz PCM chunks are relayed to the browser and scheduled immediately. The final partial clause is spoken when Live finishes. Audible start depends on network and Fish generation time.
- The Live model uses an audio output modality to provide output transcription. Its native audio is discarded so Fish Audio is the only audible voice.
- Use headphones for the most reliable interruption; speaker echo can trigger local voice activity detection.
