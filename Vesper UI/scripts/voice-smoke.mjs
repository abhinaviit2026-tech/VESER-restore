import { spawnSync } from 'node:child_process';
import { WebSocket } from 'ws';

const generated = spawnSync('ffmpeg', [
  '-hide_banner', '-loglevel', 'error', '-f', 'lavfi',
  '-i', "flite=text='Hello Vesper, can you hear me?':voice=slt",
  '-ar', '16000', '-ac', '1', '-f', 's16le', 'pipe:1'
], { maxBuffer: 2 * 1024 * 1024 });
if (generated.status !== 0) throw new Error('Could not generate test microphone audio.');

const ws = new WebSocket('ws://127.0.0.1:3000/live');
let input = '', output = '', audioBytes = 0, completed = false;
const timeout = setTimeout(() => { ws.close(); process.exitCode = 1; console.error('Voice smoke test timed out.'); }, 60000);
ws.on('open', () => ws.send(JSON.stringify({ type: 'init' })));
ws.on('message', raw => {
  const message = JSON.parse(raw.toString());
  if (message.type === 'ready') {
    let offset = 0;
    const timer = setInterval(() => {
      if (offset >= generated.stdout.length) {
        clearInterval(timer);
        ws.send(JSON.stringify({ type: 'audioEnd' }));
        return;
      }
      const chunk = generated.stdout.subarray(offset, offset + 3200);
      offset += chunk.length;
      ws.send(JSON.stringify({ type: 'audio', data: chunk.toString('base64') }));
    }, 100);
  }
  if (message.type === 'transcript' && message.role === 'user') input += message.text;
  if (message.type === 'transcript' && message.role === 'assistant') output += message.text;
  if (message.type === 'audio') audioBytes += Buffer.from(message.data, 'base64').length;
  if (message.type === 'error') { console.error(message.message); process.exitCode = 1; clearTimeout(timeout); ws.close(); }
  if (message.type === 'turnComplete') {
    completed = true;
    clearTimeout(timeout);
    ws.close();
    console.log(JSON.stringify({ input, output, fishAudioBytes: audioBytes }));
    if (!input || !output || !audioBytes) process.exitCode = 1;
  }
});
ws.on('close', () => { if (!completed && !process.exitCode) { clearTimeout(timeout); process.exitCode = 1; } });
