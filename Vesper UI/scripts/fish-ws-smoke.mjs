import { readFileSync } from 'node:fs';
import { WebSocket } from 'ws';
import { encode, decode } from '@msgpack/msgpack';

const credentials = Object.fromEntries(readFileSync(new URL('../.env', import.meta.url), 'utf8').trim().split(/\r?\n/).map(line => line.split(/=(.*)/s).slice(0, 2)));
const started = performance.now();
const ws = new WebSocket('wss://api.fish.audio/v1/tts/live', { headers: { Authorization: `Bearer ${credentials.FISH_API_KEY}`, model: 's2.1-pro-free' } });
let chunks = 0, bytes = 0, firstMs, sentRest = false;
const timeout = setTimeout(() => { console.error('Fish live TTS timed out.'); ws.terminate(); process.exitCode = 1; }, 30000);
ws.on('open', () => {
  ws.send(encode({ event: 'start', request: { text: '', reference_id: credentials.FISH_VOICE_ID, format: 'pcm', sample_rate: 24000, latency: 'low', min_chunk_length: 0 } }));
  ws.send(encode({ event: 'text', text: 'Hello, I am ready, ' }));
  ws.send(encode({ event: 'flush' }));
});
ws.on('message', data => {
  const event = decode(data);
  if (event.event === 'audio') {
    chunks++; bytes += event.audio.length; firstMs ??= Math.round(performance.now() - started);
    if (!sentRest) {
      sentRest = true;
      ws.send(encode({ event: 'text', text: 'and I can hear you now. ' }));
      ws.send(encode({ event: 'flush' }));
      ws.send(encode({ event: 'stop' }));
    }
  }
  if (event.event === 'finish') { clearTimeout(timeout); console.log(JSON.stringify({ reason: event.reason, chunks, bytes, firstMs, firstClausePlayedBeforeStop: sentRest })); ws.close(); if (event.reason !== 'stop' || !bytes || !sentRest) process.exitCode = 1; }
});
ws.on('unexpected-response', (_request, response) => { clearTimeout(timeout); console.error(`Fish live connection HTTP ${response.statusCode}`); process.exitCode = 1; });
ws.on('error', error => { clearTimeout(timeout); console.error(`Fish live connection error: ${error.code || error.name}`); process.exitCode = 1; });
