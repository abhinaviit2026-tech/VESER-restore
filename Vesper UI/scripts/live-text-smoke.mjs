import { readFileSync } from 'node:fs';
import { GoogleGenAI, Modality } from '@google/genai';

const values = Object.fromEntries(readFileSync(new URL('../.env', import.meta.url), 'utf8').trim().split(/\r?\n/).map(line => line.split(/=(.*)/s).slice(0, 2)));
const ai = new GoogleGenAI({ apiKey: values.GEMINI_API_KEY });
let session, full = '', chunks = 0, outputChunks = 0, partChunks = 0;
const done = new Promise((resolve, reject) => {
  const timer = setTimeout(() => reject(new Error('Live text timed out.')), 20000);
  ai.live.connect({
    model: 'gemini-3.1-flash-live-preview',
    config: {
      responseModalities: [Modality.AUDIO],
      inputAudioTranscription: {},
      outputAudioTranscription: {},
      systemInstruction: { parts: [{ text: 'Answer briefly and naturally.' }] }
    },
    callbacks: {
      onopen: () => {},
      onmessage: message => {
        const content = message.serverContent;
        if (content?.outputTranscription?.text) { full += content.outputTranscription.text; chunks++; outputChunks++; }
        for (const part of content?.modelTurn?.parts || []) if (part.text) { full += part.text; chunks++; partChunks++; }
        if (content?.turnComplete) { clearTimeout(timer); resolve(); }
      },
      onerror: error => { clearTimeout(timer); reject(error); },
      onclose: event => { if (!full) { clearTimeout(timer); reject(new Error(`Live text closed: ${event?.code || 'unknown'}`)); } }
    }
  }).then(connected => {
    session = connected;
    session.sendClientContent({ turns: [{ role: 'user', parts: [{ text: 'Say hello in one sentence.' }] }], turnComplete: true });
  }).catch(reject);
});
try { await done; console.log(JSON.stringify({ chunks, outputChunks, partChunks, text: full.slice(0, 180) })); if (!full.trim()) process.exitCode = 1; }
catch (error) { console.error(`Live text failed: ${String(error.message).replace(/AQ\.[A-Za-z0-9_-]+/g, '[redacted]')}`); process.exitCode = 1; }
finally { session?.close(); }
