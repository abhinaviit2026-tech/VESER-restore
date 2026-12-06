/** Shared WebSocket transport for the VESPER Python bridge. */
// Transport only: all feature handling remains inside vesper.py.
// Match the Python bridge's explicit IPv4 bind; "localhost" may resolve to ::1.
const URL = import.meta.env.VITE_VESPER_BRIDGE_URL || 'ws://127.0.0.1:8765';
const REPLY_TIMEOUT_MS = 120000;

let ws = null;
let backoff = 500;
let reconnectTimer = null;
let refCount = 0;
let closeGraceTimer = null;

let state = {
  state: 'idle',
  amplitude: 0,
  status: '',
  connected: false,
};

const stateSubs = new Set();
const eventSubs = new Set();
const pending = new Map();

function emitState() {
  for (const fn of stateSubs) {
    try { fn(state); } catch { /* subscriber isolation */ }
  }
}

function setConnected(connected) {
  if (state.connected !== connected) {
    state = { ...state, connected };
    emitState();
  }
}

function connect() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
  try {
    ws = new WebSocket(URL);
  } catch {
    scheduleReconnect();
    return;
  }

  ws.onopen = () => {
    backoff = 500;
    setConnected(true);
  };

  ws.onmessage = (event) => {
    let msg;
    try { msg = JSON.parse(event.data); } catch { return; }
    if (!msg || typeof msg !== 'object') return;

    const waiting = msg.id ? pending.get(msg.id) : null;
    if (waiting) {
      clearTimeout(waiting.timer);
      pending.delete(msg.id);
      if (msg.ok === false || msg.type === 'error') {
        waiting.reject(new Error(msg.error || msg.message || 'Request failed'));
      } else {
        waiting.resolve(msg);
      }
      return;
    }

    for (const fn of eventSubs) {
      try { fn(msg); } catch { /* subscriber isolation */ }
    }

    // Work and capability events have their own state payloads. Only voice
    // state messages may update the avatar and voice status.
    if (msg.type !== 'state' && (msg.type || typeof msg.state !== 'string')) return;
    state = {
      ...state,
      state: msg.state ?? state.state,
      amplitude: typeof msg.amplitude === 'number' ? msg.amplitude : 0,
      status: msg.status ?? '',
    };
    emitState();
  };

  ws.onclose = () => {
    setConnected(false);
    for (const [id, waiting] of pending) {
      clearTimeout(waiting.timer);
      waiting.reject(new Error('offline'));
      pending.delete(id);
    }
    scheduleReconnect();
  };

  ws.onerror = () => {
    try { ws?.close(); } catch { /* noop */ }
  };
}

function scheduleReconnect() {
  if (reconnectTimer) return;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connect();
  }, backoff);
  backoff = Math.min(backoff * 1.6, 5000);
}

export function subscribe(fn) {
  stateSubs.add(fn);
  fn(state);
  return () => stateSubs.delete(fn);
}

export function subscribeEvents(fn) {
  eventSubs.add(fn);
  return () => eventSubs.delete(fn);
}

export function getState() {
  return state;
}

/** Send any bridge protocol request and resolve with its complete response. */
export function request(type, payload = {}) {
  return new Promise((resolve, reject) => {
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      reject(new Error('offline'));
      return;
    }
    const id = crypto?.randomUUID?.() || String(Date.now() + Math.random());
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(new Error('timeout'));
    }, REPLY_TIMEOUT_MS);
    pending.set(id, { resolve, reject, timer });
    try {
      ws.send(JSON.stringify({ ...payload, type, id }));
    } catch (error) {
      clearTimeout(timer);
      pending.delete(id);
      reject(error);
    }
  });
}

export function send(text) {
  return request('text', { message: text }).then((msg) => msg.text ?? '');
}

export function sendEvent(type, payload) {
  if (ws?.readyState !== WebSocket.OPEN) return false;
  ws.send(JSON.stringify({ ...payload, type }));
  return true;
}

export function acquire() {
  refCount += 1;
  if (closeGraceTimer) {
    clearTimeout(closeGraceTimer);
    closeGraceTimer = null;
  }
  connect();
  return () => {
    refCount -= 1;
    if (refCount <= 0) {
      closeGraceTimer = setTimeout(() => {
        if (refCount <= 0 && ws) {
          try { ws.close(); } catch { /* noop */ }
          ws = null;
        }
      }, 1000);
    }
  };
}
