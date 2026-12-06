import net from 'node:net';
import { closeSync, existsSync, mkdirSync, openSync, readFileSync, unlinkSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { createInterface } from 'node:readline';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const uiRoot = path.resolve(here, '..');
const projectRoot = path.resolve(uiRoot, '..');
const bridgePort = Number(process.env.VESPER_BRIDGE_PORT || 8765);
const bridgeHost = process.env.VESPER_BRIDGE_HOST || '127.0.0.1';
const mode = process.argv[2] === 'preview' ? 'preview' : 'dev';
const viteArgs = process.argv.slice(3);
const viteEntry = path.join(uiRoot, 'node_modules', 'vite', 'bin', 'vite.js');
const runtimeDir = path.join(projectRoot, 'runtime');
const backendLog = path.join(runtimeDir, 'vesper-ui-backend.log');
const backendLock = path.join(runtimeDir, 'vesper-ui-backend.lock');
const uiHost = process.env.VESPER_UI_HOST || '127.0.0.1';
const uiPort = Number(process.env.VESPER_UI_PORT || 5173);
const uiUrl = `http://${uiHost}:${uiPort}`;
const windowsControl = path.join(projectRoot, 'scripts', 'vesper-windows-control.ps1');
const projectPython = process.platform === 'win32'
  ? path.join(projectRoot, 'jarvis_env', 'Scripts', 'python.exe')
  : path.join(projectRoot, 'jarvis_env', 'bin', 'python');
const python = process.env.VESPER_PYTHON
  || (existsSync(projectPython) ? projectPython : (process.platform === 'win32' ? 'python' : 'python3'));

let backend = null;
let frontend = null;
let shuttingDown = false;
let ownsBackendLock = false;
let wakeListener = null;
let wakeInProgress = false;
let stopInProgress = false;

function processExists(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

function acquireBackendLock() {
  mkdirSync(runtimeDir, { recursive: true });
  for (let attempt = 0; attempt < 2; attempt += 1) {
    try {
      const fd = openSync(backendLock, 'wx');
      writeFileSync(fd, `${process.pid}\n`, 'utf8');
      closeSync(fd);
      ownsBackendLock = true;
      return true;
    } catch (error) {
      if (error?.code !== 'EEXIST') throw error;
      let ownerPid = 0;
      try {
        ownerPid = Number.parseInt(readFileSync(backendLock, 'utf8').trim(), 10);
      } catch {}
      if (processExists(ownerPid)) return false;
      try {
        unlinkSync(backendLock);
      } catch {
        return false;
      }
    }
  }
  return false;
}

function releaseBackendLock() {
  if (!ownsBackendLock) return;
  try {
    unlinkSync(backendLock);
  } catch {}
  ownsBackendLock = false;
}

function isListening() {
  return new Promise((resolve) => {
    const socket = net.createConnection({ host: bridgeHost, port: bridgePort });
    let settled = false;
    const finish = (ready) => {
      if (settled) return;
      settled = true;
      socket.removeAllListeners();
      socket.destroy();
      resolve(ready);
    };
    socket.setTimeout(500);
    socket.once('connect', () => {
      const key = randomBytes(16).toString('base64');
      socket.write([
        'GET / HTTP/1.1',
        `Host: ${bridgeHost}:${bridgePort}`,
        'Upgrade: websocket',
        'Connection: Upgrade',
        `Sec-WebSocket-Key: ${key}`,
        'Sec-WebSocket-Version: 13',
        '',
        '',
      ].join('\r\n'));
    });
    socket.on('data', (chunk) => {
      finish(chunk.toString('utf8').startsWith('HTTP/1.1 101'));
    });
    socket.once('timeout', () => finish(false));
    socket.once('error', () => finish(false));
  });
}

async function waitForBackend(timeoutMs = 180000) {
  const deadline = Date.now() + timeoutMs;
  while (!shuttingDown && Date.now() < deadline) {
    if (await isListening()) return;
    if (backend && backend.exitCode !== null) {
      throw new Error(`vesper.py exited with code ${backend.exitCode}; see ${backendLog}`);
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`VESPER backend did not open ${bridgeHost}:${bridgePort}`);
}

async function ensureBackend() {
  if (await isListening() || (backend && backend.exitCode === null)) return;
  if (!acquireBackendLock()) return;
  if (await isListening()) {
    releaseBackendLock();
    return;
  }
  const logFd = openSync(backendLog, 'a');
  try {
    console.log(`[VESPER] Starting vesper.py hidden on ws://${bridgeHost}:${bridgePort}`);
    backend = spawn(python, ['-u', path.join(projectRoot, 'vesper.py'), '--ui-backend'], {
      cwd: projectRoot,
      env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' },
      stdio: ['ignore', logFd, logFd],
      windowsHide: true,
      detached: true,
    });
    backend.unref();
    backend.once('error', (error) => {
      console.error(`[VESPER] Could not start hidden vesper.py: ${error.message}`);
      backend = null;
      releaseBackendLock();
    });
  } finally {
    closeSync(logFd);
  }
}

function stopChild(child) {
  if (child && child.exitCode === null && !child.killed) {
    child.kill('SIGTERM');
  }
}

function resolveChrome() {
  if (process.platform !== 'win32') return null;
  const localAppData = process.env.LOCALAPPDATA || '';
  const programFiles = process.env.ProgramFiles || process.env.PROGRAMFILES || '';
  const programFilesX86 = process.env['ProgramFiles(x86)'] || '';
  return [
    path.join(programFiles, 'Google', 'Chrome', 'Application', 'chrome.exe'),
    path.join(programFilesX86, 'Google', 'Chrome', 'Application', 'chrome.exe'),
    path.join(localAppData, 'Google', 'Chrome', 'Application', 'chrome.exe'),
  ].find((candidate) => candidate && existsSync(candidate)) || null;
}

function openUiInChrome() {
  const chrome = resolveChrome();
  if (!chrome) {
    console.warn('[VESPER] Google Chrome was not found; UI was not opened automatically.');
    return;
  }
  // Chrome routes a URL to its last used profile and normal browser window.
  const browser = spawn(chrome, [uiUrl], {
    detached: true,
    stdio: 'ignore',
    windowsHide: false,
  });
  browser.on('error', (error) => console.warn(`[VESPER] Chrome: ${error.message}`));
  browser.unref();
  console.log(`[VESPER] Opened UI in Chrome: ${uiUrl}`);
}

async function showVesperUi(fullscreen = false) {
  const action = fullscreen ? 'focus-fullscreen' : 'focus';
  const [result] = await once(runWindowsControl(action), 'exit');
  if (result === 0 || shuttingDown || stopInProgress || (fullscreen && result !== 2)) return;
  openUiInChrome();
  if (!fullscreen) return;
  // Chrome can forward the URL to an existing process before the tab is ready.
  for (let attempt = 0; attempt < 5 && !shuttingDown && !stopInProgress; attempt++) {
    await new Promise(resolve => setTimeout(resolve, 300));
    const [status] = await once(runWindowsControl(action), 'exit');
    if (status !== 2) return;
  }
}

function runWindowsControl(action, stdio = 'inherit') {
  return spawn('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
    '-File', windowsControl, '-Action', action], { cwd: projectRoot, stdio, windowsHide: true });
}

function requestVoice(type, details = {}, timeoutMs = 5000) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(`ws://${bridgeHost}:${bridgePort}`);
    const id = randomBytes(12).toString('hex');
    const finish = (error) => {
      clearTimeout(timer);
      ws.close();
      if (error) reject(error);
      else resolve();
    };
    const timer = setTimeout(() => finish(new Error('Voice bridge request timed out')), timeoutMs);
    ws.onopen = () => ws.send(JSON.stringify({ type, id, ...details }));
    ws.onmessage = ({ data }) => {
      const reply = JSON.parse(data);
      if (reply.id === id) finish(reply.ok === false ? new Error(reply.error) : null);
    };
    ws.onerror = () => finish(new Error('Voice bridge unavailable'));
  });
}

async function wakeVesper() {
  if (wakeInProgress || stopInProgress || shuttingDown) return;
  wakeInProgress = true;
  const id = randomBytes(12).toString('hex');
  let completeAnimation;
  try {
    const animation = new Promise(resolve => {
      const finish = message => {
        if (message && (message.type !== 'vesper:wake-animation-done' || message.id !== id)) return;
        clearTimeout(timer);
        frontend?.off('message', finish);
        resolve();
      };
      completeAnimation = finish;
      const timer = setTimeout(finish, 30000);
      frontend?.on('message', finish);
      if (frontend?.connected) frontend.send({ type: 'vesper:wake-animation', id }, error => {
        if (error) finish();
      });
      else finish();
    });
    await Promise.all([
      showVesperUi(true),
      (async () => {
        await ensureBackend();
        try { await waitForBackend(); } finally { releaseBackendLock(); }
        if (!stopInProgress && !shuttingDown) {
          await requestVoice('start', { mode: 'live', trigger: 'wake phrase', wake_id: id });
        }
      })(),
      animation,
    ]);
    if (!stopInProgress && !shuttingDown) {
      await requestVoice('wake_ready', { wake_id: id });
    }
  } catch (error) {
    console.warn(`[VESPER] Voice wake: ${error.message}`);
  } finally {
    completeAnimation?.();
    if (frontend?.connected) frontend.send({ type: 'vesper:wake-animation', id: null }, () => {});
    wakeInProgress = false;
  }
}

function startWakeListener(useWindowsSpeech = false) {
  if (process.platform !== 'win32') return;
  const stdio = ['ignore', 'pipe', 'inherit'];
  wakeListener = useWindowsSpeech
    ? runWindowsControl('listen', stdio)
    : spawn(python, ['-u', path.join(projectRoot, 'scripts', 'vesper_wake_listener.py')], {
      cwd: projectRoot,
      stdio: ['pipe', 'pipe', 'inherit'],
      windowsHide: true,
    });
  createInterface({ input: wakeListener.stdout }).on('line', (line) => {
    if (line === 'ready') console.log("[VESPER] Listening for: Wake up / Wake up Vesper, Daddy's home");
    if (line === 'wake') {
      console.log('[VESPER] Wake phrase detected.');
      void wakeVesper();
    }
    if (process.env.VESPER_WAKE_DEBUG === '1' && /^(confidence|mic signal|rejected) /.test(line)) {
      console.log(`[VESPER] Wake recognition ${line}`);
    }
  });
  const onStop = (reason) => {
    if (shuttingDown || stopInProgress) return;
    console.warn(`[VESPER] Wake listener stopped (${reason}).`);
    if (!useWindowsSpeech) startWakeListener(true);
  };
  wakeListener.once('error', (error) => onStop(error.message));
  wakeListener.once('exit', (code) => onStop(`code ${code}`));
}

async function shutdownFromUi(message) {
  if (message?.type !== 'vesper:shutdown' || stopInProgress || shuttingDown) return;
  stopInProgress = true;
  try {
    if (process.platform !== 'win32') throw new Error('Stack shutdown requires Windows.');
    if (await isListening()) await requestVoice('stop', {}, 3000).catch(() => {});
    const [result] = await once(runWindowsControl(message.sleep ? 'sleep' : 'shutdown'), 'exit');
    if (result !== 0) throw new Error('Some Vesper services could not stop. Check the launcher output.');
    if (message.sleep && await isListening()) throw new Error('Vesper backend is still running.');
    frontend.send({ type: 'vesper:shutdown-result', ok: true });
    if (message.sleep) {
      backend = null;
      stopInProgress = false;
      return;
    }
    // Give Vite time to send the result before stopping the UI server.
    setTimeout(() => shutdown(), 500);
  } catch (error) {
    stopInProgress = false;
    if (frontend.connected) frontend.send({ type: 'vesper:shutdown-result', error: error.message });
  }
}

async function waitForUi(timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const ready = await new Promise((resolve) => {
      const socket = net.createConnection({ host: uiHost, port: uiPort });
      const finish = (value) => {
        socket.removeAllListeners();
        socket.destroy();
        resolve(value);
      };
      socket.setTimeout(500);
      socket.once('connect', () => finish(true));
      socket.once('timeout', () => finish(false));
      socket.once('error', () => finish(false));
    });
    if (ready) return true;
    if (frontend?.exitCode !== null) return false;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  return false;
}

function shutdown(exitCode = 0) {
  if (shuttingDown) return;
  shuttingDown = true;
  if (wakeListener?.stdin) wakeListener.stdin.end();
  else stopChild(wakeListener);
  stopChild(frontend);
  // The hidden backend intentionally survives a Vite/terminal close. Reopening
  // the UI reuses the same persistent VESPER engine and avoids Intel/Fortran
  // native runtimes aborting on a Windows console-close event.
  releaseBackendLock();
  process.exitCode = exitCode;
}

process.once('SIGINT', () => shutdown(0));
process.once('SIGTERM', () => shutdown(0));

try {
  await ensureBackend();

  // Do not make the interface wait for heavy model/memory imports. The shared
  // UI socket already reconnects automatically when vesper.py becomes ready.
  console.log('[VESPER] Starting UI immediately; vesper.py will connect in the background...');
  frontend = spawn(process.execPath, [viteEntry, mode, '--host', uiHost, '--port', String(uiPort), '--strictPort', ...viteArgs], {
    cwd: uiRoot,
    env: { ...process.env, VITE_VESPER_BRIDGE_URL: `ws://${bridgeHost}:${bridgePort}` },
    stdio: ['inherit', 'inherit', 'inherit', 'ipc'],
    windowsHide: true,
  });
  frontend.on('message', (message) => void shutdownFromUi(message));
  frontend.once('error', (error) => {
    console.error(`[VESPER] Could not start Vite: ${error.message}`);
    shutdown(1);
  });
  frontend.once('exit', (code) => shutdown(code ?? 0));

  waitForUi().then((ready) => {
    if (ready && !shuttingDown) {
      if (process.platform === 'win32' && process.env.VESPER_OPEN_UI !== '0') {
        showVesperUi().catch((error) => console.warn(`[VESPER] Could not show UI: ${error.message}`));
      }
      startWakeListener();
    }
    else console.error(`[VESPER] UI did not open on ${uiUrl}`);
  });

  waitForBackend()
    .then(() => {
      console.log('[VESPER] Hidden vesper.py backend is ready.');
      releaseBackendLock();
    })
    .catch((error) => {
      releaseBackendLock();
      console.error(`[VESPER] Backend startup failed: ${error.message}`);
    });
} catch (error) {
  console.error(`[VESPER] Startup failed: ${error.message}`);
  shutdown(1);
}
