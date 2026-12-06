import { WebSocket } from 'ws';

const status = await (await fetch('http://127.0.0.1:3000/health')).json();
if (!status.configured) throw new Error('Local server credentials are missing.');
const redact = value => String(value || '').replace(/AQ\.[A-Za-z0-9_-]+|sk-fish-[A-Za-z0-9_-]+/g, '[redacted]');
const ws = new WebSocket('ws://127.0.0.1:3000/live');
let gotReady = false, gotAnswer = false, gotAudio = false, finished = false, sentAt, firstClauseMs, firstAudioMs;
const clauses = [];
const timeout = setTimeout(() => { console.error('Timed out waiting for the end-to-end response.'); ws.close(); process.exitCode = 1; }, 90000);
ws.on('open', () => ws.send(JSON.stringify({ type: 'init' })));
ws.on('message', raw => {
  const message = JSON.parse(raw.toString());
  if (message.type === 'ready') { gotReady = true; console.log('Gemini Live connected.'); sentAt = performance.now(); ws.send(JSON.stringify({ type: 'text', text: 'Aap kaise hain? Ek chhota jawab dein.' })); }
  if (message.type === 'transcript' && message.role === 'assistant') { gotAnswer = true; firstClauseMs ??= Math.round(performance.now() - sentAt); clauses.push(message.text.trim()); }
  if (message.type === 'audio') { gotAudio = true; firstAudioMs ??= Math.round(performance.now() - sentAt); }
  if (message.type === 'error') { console.error('Provider error:', redact(message.message)); clearTimeout(timeout); ws.close(); process.exitCode = 1; }
  if (message.type === 'turnComplete') {
    finished = true; clearTimeout(timeout); ws.close();
    console.log(JSON.stringify({ liveConnected: gotReady, liveAnswered: gotAnswer, fishAudioReturned: gotAudio, firstClauseMs, firstAudioMs, answer: clauses.join(' ') }));
    if (!gotReady || !gotAnswer || !gotAudio || /[\u0900-\u097F]/u.test(clauses.join(' '))) process.exitCode = 1;
  }
});
ws.on('close', () => { if (!finished && !process.exitCode) { clearTimeout(timeout); process.exitCode = 1; console.error('Connection closed before response completed.'); } });
