import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { spawn } from 'node:child_process';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

const isLoopback = req => /^(?:::ffff:)?127\.0\.0\.1$|^::1$/.test(req.socket.remoteAddress)
  && /^(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$/.test(req.headers.host);
const isSameOrigin = req => isLoopback(req) && req.headers['sec-fetch-site'] === 'same-origin'
  && req.headers.origin === `http://${req.headers.host}`;

function desktopStartupAudio() {
  let playing = null;
  function attach(server) {
    server.middlewares.use('/__vesper/startup-profile', async (req, res) => {
      if (req.method !== 'GET' || !isLoopback(req)) return res.writeHead(403).end();
      let output = 'fish';
      try {
        const data = JSON.parse(await readFile(new URL('../data/continuity_core/state.json', import.meta.url), 'utf8'));
        if (['gemini', 'sapi'].includes(data.settings?.voice_output)) output = data.settings.voice_output;
      } catch {}
      res.writeHead(200, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' })
        .end(JSON.stringify({ output }));
    });
    server.middlewares.use('/__vesper/startup-audio', (req, res) => {
      if (req.method !== 'POST' || !isSameOrigin(req) || process.platform !== 'win32') {
        res.writeHead(403).end();
        return;
      }
      if (!playing) {
        const visual = new URL(req.url, 'http://localhost').searchParams.get('visual');
        const file = visual === 'nexia' ? 'voice-of-ui.wav' : 'vesper-male.wav';
        const audioPath = fileURLToPath(new URL(`./public/${file}`, import.meta.url));
        playing = new Promise(resolve => {
          const player = spawn('powershell.exe', [
            '-NoProfile', '-NonInteractive', '-Command',
            "$ErrorActionPreference = 'Stop'; $audio = [System.Media.SoundPlayer]::new($env:VESPER_STARTUP_WAV); $audio.PlaySync()",
          ], {
            env: { ...process.env, VESPER_STARTUP_WAV: audioPath },
            windowsHide: true,
            stdio: 'ignore',
          });
          player.once('error', () => resolve(503));
          player.once('exit', code => resolve(code === 0 ? 204 : 503));
        }).finally(() => { playing = null; });
      }
      playing.then(status => res.writeHead(status).end());
    });
  }
  return { name: 'vesper-desktop-startup-audio', configureServer: attach, configurePreviewServer: attach };
}

function desktopWakeAnimation() {
  function attach(server) {
    const clients = new Set();
    let wakeId = null;
    const send = (client, id) => client.write(`data: ${JSON.stringify(id)}\n\n`);
    const receive = (message) => {
      if (message?.type !== 'vesper:wake-animation') return;
      wakeId = message.id;
      for (const client of clients) send(client, wakeId);
    };
    process.on('message', receive);
    server.httpServer?.once('close', () => {
      process.off('message', receive);
      for (const client of clients) client.end();
    });
    server.middlewares.use('/__vesper/wake', (req, res) => {
      if (!isLoopback(req)) return res.writeHead(403).end();
      if (req.method === 'GET' && req.headers['sec-fetch-site'] === 'same-origin') {
        res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store' });
        clients.add(res);
        send(res, wakeId);
        res.on('close', () => clients.delete(res));
        return;
      }
      const id = new URL(req.url, 'http://localhost').searchParams.get('id');
      if (req.method !== 'POST' || !isSameOrigin(req) || !wakeId || id !== wakeId) {
        return res.writeHead(403).end();
      }
      wakeId = null;
      process.send?.({ type: 'vesper:wake-animation-done', id });
      res.writeHead(204).end();
    });
  }
  return { name: 'vesper-desktop-wake', configureServer: attach, configurePreviewServer: attach };
}

function desktopShutdown() {
  let pending = false;
  const attach = (server) => {
    server.middlewares.use('/__vesper/shutdown', (req, res) => {
      const reply = (code, payload) => {
        res.writeHead(code, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
        res.end(JSON.stringify(payload));
      };
      const loopback = /^(?:::ffff:)?127\.0\.0\.1$|^::1$/;
      const localHost = /^(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$/;
      const action = req.headers['x-vesper-action'];
      if (req.method !== 'POST' || !loopback.test(req.socket.remoteAddress)
          || !localHost.test(req.headers.host)
          || req.headers.origin !== `http://${req.headers.host}`
          || !['shutdown', 'sleep'].includes(action)) {
        reply(403, { error: 'Shutdown is available from the local Vesper UI.' });
        return;
      }
      if (!process.connected || !process.send) {
        reply(503, { error: 'Start Vesper through its launcher to use shutdown.' });
        return;
      }
      if (pending) {
        reply(409, { error: 'Vesper is already shutting down.' });
        return;
      }

      pending = true;
      const finish = (error) => {
        clearTimeout(timer);
        process.off('message', onMessage);
        pending = false;
        reply(error ? 500 : 200, error ? { error } : { ok: true });
      };
      const onMessage = (message) => {
        if (message?.type === 'vesper:shutdown-result') finish(message.error);
      };
      const timer = setTimeout(() => finish('Shutdown timed out. Check the launcher output.'), 60000);
      process.on('message', onMessage);
      process.send({ type: 'vesper:shutdown', sleep: action === 'sleep' }, (error) => {
        if (error && pending) finish('Could not reach the Vesper launcher.');
      });
    });
  };
  return { name: 'vesper-desktop-shutdown', configureServer: attach, configurePreviewServer: attach };
}

export default defineConfig({
  plugins: [react(), desktopShutdown(), desktopStartupAudio(), desktopWakeAnimation()]
});
