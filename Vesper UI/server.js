import express from 'express';
import http from 'node:http';
import { readFileSync } from 'node:fs';
import { WebSocket, WebSocketServer } from 'ws';
import { GoogleGenAI, Modality, StartSensitivity, EndSensitivity } from '@google/genai';
import { NaturalClauseChunker } from './speech.js';
import { FishStream } from './fish-stream.js';

const PORT = Number(process.env.PORT || 3000);
const LIVE_MODEL = process.env.GEMINI_LIVE_MODEL || 'gemini-3.1-flash-live-preview';
const FISH_MODEL = process.env.FISH_MODEL || 's2.1-pro-free';
const app = express();
function loadSavedCredentials() {
  let contents;
  try { contents = readFileSync(new URL('.env', import.meta.url), 'utf8'); }
  catch (error) { if (error.code === 'ENOENT') return {}; throw error; }
  const values = {};
  for (const line of contents.split(/\r?\n/)) {
    const entry = /^([A-Z_]+)=(.*)$/.exec(line.trim());
    if (entry) values[entry[1]] = entry[2].trim();
  }
  return { geminiKey: values.GEMINI_API_KEY, fishKey: values.FISH_API_KEY, voiceId: values.FISH_VOICE_ID };
}
const sessionConfig = loadSavedCredentials();
app.use(express.static('public'));
app.get('/health', (_req, res) => res.json({ ok: true, liveModel: LIVE_MODEL, configured: Boolean(sessionConfig.geminiKey && sessionConfig.fishKey && sessionConfig.voiceId) }));
const server = http.createServer(app);
const wss = new WebSocketServer({ server, path: '/live', maxPayload: 1024 * 1024 });
const send = (ws, payload) => { if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(payload)); };

wss.on('connection', (ws) => {
  let live, fishKey, voiceId, fish, turn = 0, closed = false, connecting = false;
  let userTurnOpen = false, replyStarted = false, finishing = false;
  let clause = new NaturalClauseChunker();
  let voiceQueue = Promise.resolve();

  function cancel() {
    turn++;
    fish?.cancel();
    fish = undefined;
    clause = new NaturalClauseChunker();
    voiceQueue = Promise.resolve();
    userTurnOpen = replyStarted = finishing = false;
    send(ws, { type: 'interrupted' });
  }

  function startReply() {
    if (replyStarted) return;
    replyStarted = true;
    const id = turn;
    fish = new FishStream({
      apiKey: fishKey, voiceId, model: FISH_MODEL,
      onAudio: audio => { if (id === turn) send(ws, { type: 'audio', data: audio.toString('base64'), sampleRate: 24000 }); }
    });
    send(ws, { type: 'thinking' });
  }

  function speakPhrase(phrase) {
    if (!phrase) return;
    startReply();
    send(ws, { type: 'transcript', role: 'assistant', text: `${phrase} ` });
    const voice = fish;
    voiceQueue = voiceQueue.then(() => voice.sendText(phrase));
    voiceQueue.catch(() => {});
  }

  async function finishReply() {
    if (finishing) return;
    finishing = true;
    for (const phrase of clause.finish()) speakPhrase(phrase);
    const id = turn, voice = fish;
    try {
      if (voice) { await voiceQueue; await voice.finish(); }
      if (id === turn) { send(ws, { type: 'answerComplete' }); send(ws, { type: 'turnComplete' }); }
    } catch (error) {
      if (id === turn) send(ws, { type: 'error', message: error.message });
      voice?.cancel();
    } finally {
      if (id === turn) {
        fish = undefined;
        clause = new NaturalClauseChunker();
        voiceQueue = Promise.resolve();
        userTurnOpen = replyStarted = finishing = false;
      }
    }
  }
  async function connect(message) {
    const geminiKey = String(message.geminiKey || sessionConfig.geminiKey || '').trim();
    fishKey = String(message.fishKey || sessionConfig.fishKey || '').trim();
    voiceId = String(message.voiceId || sessionConfig.voiceId || '').trim();
    if (!geminiKey || !fishKey || !voiceId) throw new Error('Gemini key, Fish Audio key, and Fish voice ID are required.');
    const ai = new GoogleGenAI({ apiKey: geminiKey });
    live = await ai.live.connect({
      model: LIVE_MODEL,
      config: {
        responseModalities: [Modality.AUDIO],
        inputAudioTranscription: {},
        outputAudioTranscription: {},
        realtimeInputConfig: {
          automaticActivityDetection: {
            disabled: false,
            startOfSpeechSensitivity: StartSensitivity.START_SENSITIVITY_LOW,
            endOfSpeechSensitivity: EndSensitivity.END_SENSITIVITY_LOW,
            prefixPaddingMs: 100,
            silenceDurationMs: 300
          }
        },
        systemInstruction: { parts: [{ text: 'You are VESPER, a fast and natural voice assistant. Always answer in English only, even if the user speaks or writes in another language. Do not use Hindi, Hinglish, transliterated Hindi, or any other non-English words in your replies. Keep answers concise and conversational. Use commas only at natural pauses within a thought, and full stops only when a sentence is complete. Never force punctuation to meet a word count. Prefer short, fluent clauses so speech can start early. Avoid markdown, lists, filler, and announcing what you are about to do.' }] }
      },
      callbacks: {
        onopen: () => send(ws, { type: 'ready', liveModel: LIVE_MODEL }),
        onmessage: (message) => {
          const content = message.serverContent;
          if (content?.interrupted) cancel();
          if (content?.inputTranscription?.text) {
            send(ws, { type: 'transcript', role: 'user', text: content.inputTranscription.text, fresh: !userTurnOpen });
            userTurnOpen = true;
            startReply();
          }
          if (content?.outputTranscription?.text) {
            for (const phrase of clause.push(content.outputTranscription.text)) speakPhrase(phrase);
          }
          if (content?.turnComplete) void finishReply();
        },
        onerror: (error) => send(ws, { type: 'error', message: error.message || 'Gemini Live failed.' }),
        onclose: (event) => { if (!closed) { send(ws, { type: 'error', message: `Gemini Live closed${event?.reason ? `: ${event.reason}` : ''}` }); ws.close(); } }
      }
    });
  }
  ws.on('message', async (raw) => {
    try {
      const message = JSON.parse(raw.toString());
      if (message.type === 'init' && !live && !connecting) {
        connecting = true;
        try { await connect(message); } finally { connecting = false; }
      }
      else if (message.type === 'audio' && live && typeof message.data === 'string') live.sendRealtimeInput({ audio: { data: message.data, mimeType: 'audio/pcm;rate=16000' } });
      else if (message.type === 'audioEnd' && live) live.sendRealtimeInput({ audioStreamEnd: true });
      else if (message.type === 'text' && live) {
        const text = String(message.text || '').trim().slice(0, 4000);
        if (text) {
          cancel();
          send(ws, { type: 'transcript', role: 'user', text, fresh: true });
          userTurnOpen = true;
          startReply();
          live.sendClientContent({ turns: [{ role: 'user', parts: [{ text }] }], turnComplete: true });
        }
      }
      else if (message.type === 'interrupt') cancel();
    } catch (error) { send(ws, { type: 'error', message: error.message }); if (!live) ws.close(); }
  });
  ws.on('close', () => { closed = true; cancel(); live?.close(); });
});

server.listen(PORT, '127.0.0.1', () => console.log(`VESPER ready at http://localhost:${PORT}`));
