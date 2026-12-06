// Headless Fish output for VESER's existing Gemini Live/tool session.
// One long-lived process avoids reconnecting Node for every spoken turn.
import { readFileSync } from 'node:fs';
import readline from 'node:readline';
import { FishStream } from './fish-stream.js';
import { NaturalClauseChunker } from './speech.js';

const saved = {};
for (const line of readFileSync(new URL('.env', import.meta.url), 'utf8').split(/\r?\n/u)) {
  const entry = /^([A-Z_]+)=(.*)$/u.exec(line.trim());
  if (entry) saved[entry[1]] = entry[2].trim();
}
const apiKey = process.env.FISH_API_KEY || saved.FISH_API_KEY;
const voiceId = process.env.FISH_VOICE_ID || saved.FISH_VOICE_ID;
const model = process.env.FISH_MODEL || saved.FISH_MODEL || 's2.1-pro-free';
if (!apiKey || !voiceId) throw new Error('Fish voice credentials are missing.');

const emit = value => process.stdout.write(`${JSON.stringify(value)}\n`);
let turn = 0, fish, chunker, queue = Promise.resolve();

function cancel() {
  turn++;
  fish?.cancel();
  fish = undefined;
  chunker = undefined;
  queue = Promise.resolve();
}

function begin() {
  cancel();
  const id = turn;
  chunker = new NaturalClauseChunker();
  fish = new FishStream({ apiKey, voiceId, model,
    onAudio: audio => { if (id === turn) emit({ type: 'audio', turn: id, data: audio.toString('base64') }); }
  });
  fish.ready.catch(error => { if (id === turn) emit({ type: 'error', turn: id, message: error.message }); });
  emit({ type: 'begun', turn: id });
}

function speak(phrase) {
  if (!phrase) return;
  const id = turn, voice = fish;
  queue = queue.then(() => voice.sendText(phrase));
  queue.catch(error => { if (id === turn) emit({ type: 'error', turn: id, message: error.message }); });
}

async function handle(message) {
  if (message.type === 'begin') { begin(); return; }
  if (message.type === 'cancel') { cancel(); return; }
  if (!fish || !chunker) return;
  if (message.type === 'delta') {
    for (const phrase of chunker.push(String(message.text || ''))) speak(phrase);
  } else if (message.type === 'flush') {
    for (const phrase of chunker.finish()) speak(phrase);
  } else if (message.type === 'finish') {
    const id = turn, voice = fish;
    for (const phrase of chunker.finish()) speak(phrase);
    try {
      await queue;
      await voice.finish();
      if (id === turn) emit({ type: 'done', turn: id });
    } catch (error) {
      if (id === turn) emit({ type: 'error', turn: id, message: error.message });
    } finally {
      if (id === turn) { fish = undefined; chunker = undefined; queue = Promise.resolve(); }
    }
  }
}

const lines = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
lines.on('line', line => {
  try { void handle(JSON.parse(line)); }
  catch (error) { emit({ type: 'error', turn, message: error.message }); }
});
lines.on('close', () => { cancel(); process.exit(0); });
emit({ type: 'ready' });
