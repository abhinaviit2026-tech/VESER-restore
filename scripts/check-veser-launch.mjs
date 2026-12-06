import http from 'node:http';
import net from 'node:net';
import { randomBytes } from 'node:crypto';

const service = process.argv[2];
const waitSeconds = Math.max(0, Number(process.argv[3] || 0));
const host = '127.0.0.1';

function request(port, path, check) {
  return new Promise((resolve) => {
    const headers = process.env.JARVIS_TOKEN ? { 'X-Jarvis-Token': process.env.JARVIS_TOKEN } : {};
    const req = http.get({ host, port, path, headers, timeout: 1500 }, (res) => {
      let body = '';
      res.setEncoding('utf8');
      res.on('data', (chunk) => { body += chunk; });
      res.on('end', () => resolve(check(res.statusCode, body)));
    });
    req.on('timeout', () => req.destroy());
    req.on('error', () => resolve(false));
  });
}

function websocket(port) {
  return new Promise((resolve) => {
    const socket = net.createConnection({ host, port });
    let finished = false;
    const done = (ok) => {
      if (finished) return;
      finished = true;
      socket.destroy();
      resolve(ok);
    };
    socket.setTimeout(1500);
    socket.once('connect', () => {
      socket.write([
        'GET / HTTP/1.1',
        `Host: ${host}:${port}`,
        'Upgrade: websocket',
        'Connection: Upgrade',
        `Sec-WebSocket-Key: ${randomBytes(16).toString('base64')}`,
        'Sec-WebSocket-Version: 13', '', '',
      ].join('\r\n'));
    });
    socket.once('data', (chunk) => done(chunk.toString('utf8').startsWith('HTTP/1.1 101')));
    socket.once('timeout', () => done(false));
    socket.once('error', () => done(false));
    socket.once('end', () => done(false));
  });
}

const checks = {
  ui: () => request(5173, '/', (code, body) => code === 200 && body.includes('<div id="root"></div>')),
  bridge: () => websocket(8765),
  command: () => request(5000, '/ping', (code, body) =>
    (code === 200 && body.includes('"status":"ok"')) ||
    (!process.env.JARVIS_TOKEN && code === 401 && body.includes('unauthorized'))),
  stream: () => request(8766, '/ping', (code, body) =>
    (code === 200 && body.includes('"status": "ok"')) ||
    (code === 200 && body.includes('"status":"ok"')) ||
    (!process.env.JARVIS_TOKEN && code === 401 && body.includes('unauthorized'))),
  live: () => request(3000, '/health', (code, body) => {
    if (code !== 200) return false;
    try {
      const data = JSON.parse(body);
      return data.ok === true && data.configured === true;
    } catch { return false; }
  }),
  'call-audio': () => websocket(8770),
  atlas: () => request(8771, '/health', (code, body) => {
    const data = json(body);
    return code === 200 && data?.service === 'VESPER Atlas' && data.ok === true;
  }),
  'ai-gateway': () => request(Number(process.env.VESPER_AI_GATEWAY_PORT || 8080), '/health/ready', (code, body) =>
    code === 200 && json(body)?.ready === true),
};

function json(body) {
  try { return JSON.parse(body); } catch { return null; }
}

async function waitFor(name) {
  const deadline = Date.now() + waitSeconds * 1000;
  do {
    if (await checks[name]()) {
      console.log(`[OK] ${name} ready`);
      return true;
    }
    if (Date.now() >= deadline) break;
    await new Promise((resolve) => setTimeout(resolve, 500));
  } while (true);
  console.error(`[ERROR] ${name} did not become ready`);
  return false;
}

const stack = ['ui', 'bridge', 'command', 'stream', 'call-audio', 'atlas', 'live'];
if (process.env.VESPER_CHECK_AI_GATEWAY === '1') stack.push('ai-gateway');
if (service !== 'stack' && !Object.hasOwn(checks, service)) {
  console.error(`Unknown service: ${service}`);
  process.exit(2);
}

const results = await Promise.all((service === 'stack' ? stack : [service]).map(waitFor));
process.exit(results.every(Boolean) ? 0 : 1);
