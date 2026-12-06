# JARVIS — Gemini Live

A local, realtime voice assistant powered by `gemini-3.1-flash-live-preview`. The browser streams microphone audio to a local Node server; the API key never reaches browser code.

## Run

1. Install dependencies: `npm install`
2. Copy `.env.example` to `.env` and add a fresh Gemini API key.
3. Start: `npm start`
4. Open `http://localhost:3000`, click **Initialize**, and allow microphone access.

Use headphones for the cleanest interruption and echo-cancellation behavior. The Live API model is preview software, so model availability and quotas depend on your Google AI project.
