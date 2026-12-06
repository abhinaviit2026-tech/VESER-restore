import 'dotenv/config';
import dotenv from 'dotenv';
import express from 'express';
import http from 'node:http';
import { WebSocketServer, WebSocket } from 'ws';
import { GoogleGenAI, Modality } from '@google/genai';

// Keep the standalone Live demo in sync with the main launcher without
// copying credentials into v/.env. The local file is ignored by git.
dotenv.config({ path: '../.vesper-api.env', override: true });

const PORT = Number(process.env.PORT || 3000);
const MODEL = 'gemini-3.1-flash-live-preview';
const app = express();
app.use(express.static('public'));
app.get('/health', (_req, res) => res.json({ ok: true, model: MODEL, configured: Boolean(process.env.GEMINI_API_KEY) }));

const server = http.createServer(app);
const wss = new WebSocketServer({ server, path: '/live' });

function send(ws, payload) {
  if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(payload));
}

wss.on('connection', async (ws) => {
  if (!process.env.GEMINI_API_KEY) {
    send(ws, { type: 'error', message: 'GEMINI_API_KEY is missing. Add it to .env and restart.' });
    return ws.close();
  }

  let session;
  try {
    const ai = new GoogleGenAI({ apiKey: process.env.GEMINI_API_KEY });
    session = await ai.live.connect({
      model: MODEL,
      config: {
        responseModalities: [Modality.AUDIO],
        inputAudioTranscription: {},
        outputAudioTranscription: {},
        speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: 'Charon' } } },
        systemInstruction: {
          parts: [{ text: `You are JARVIS, a fast, calm, highly capable personal voice assistant. Speak naturally and concisely. Address the user as "sir" occasionally, never excessively. Match the user's language; understand Hinglish. Be warm, precise, and lightly witty. This is a voice conversation, so avoid markdown, long lists, and rambling.` }]
        }
      },
      callbacks: {
        onopen: () => send(ws, { type: 'ready', model: MODEL }),
        onmessage: (message) => {
          const content = message.serverContent;
          if (content?.interrupted) send(ws, { type: 'interrupted' });
          if (content?.inputTranscription?.text) send(ws, { type: 'transcript', role: 'user', text: content.inputTranscription.text });
          if (content?.outputTranscription?.text) send(ws, { type: 'transcript', role: 'assistant', text: content.outputTranscription.text });
          for (const part of content?.modelTurn?.parts || []) {
            if (part.inlineData?.data) send(ws, { type: 'audio', data: part.inlineData.data, mimeType: part.inlineData.mimeType });
          }
          if (content?.turnComplete) send(ws, { type: 'turnComplete' });
        },
        onerror: (error) => send(ws, { type: 'error', message: error.message || 'Gemini Live connection failed.' }),
        onclose: (event) => send(ws, { type: 'status', message: `Gemini session closed${event?.reason ? `: ${event.reason}` : ''}` })
      }
    });

    ws.on('message', (raw) => {
      try {
        const message = JSON.parse(raw.toString());
        if (message.type === 'audio' && message.data) {
          session.sendRealtimeInput({ audio: { data: message.data, mimeType: 'audio/pcm;rate=16000' } });
        } else if (message.type === 'text' && message.text?.trim()) {
          session.sendRealtimeInput({ text: message.text.trim() });
        }
      } catch (error) {
        send(ws, { type: 'error', message: error.message });
      }
    });
  } catch (error) {
    send(ws, { type: 'error', message: error.message || 'Could not start Gemini Live.' });
    ws.close();
  }

  ws.on('close', () => session?.close());
});

server.listen(PORT, () => console.log(`JARVIS ready at http://localhost:${PORT}`));
