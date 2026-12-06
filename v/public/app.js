const $ = (selector) => document.querySelector(selector);
const toggle = $('#toggle');
const orb = $('#orb');
const transcript = $('#transcript');
const textInput = $('#textInput');
let socket, context, stream, source, processor, connectionTimer, playbackAt = 0, active = false;
let partial = { user: null, assistant: null };

function setStatus(text, online = false) {
  $('#status').textContent = text;
  $('.connection').classList.toggle('online', online);
}

function setMode(mode) {
  orb.classList.toggle('active', mode === 'listening');
  orb.classList.toggle('speaking', mode === 'speaking');
  $('#eyebrow').textContent = mode === 'speaking' ? 'JARVIS RESPONDING' : mode === 'listening' ? 'LISTENING · SPEAK NATURALLY' : 'VOICE INTERFACE STANDBY';
  $('#headline').textContent = mode === 'speaking' ? 'Speaking.' : mode === 'listening' ? 'I’m listening.' : 'Ready when you are.';
}

function addTranscript(role, text) {
  transcript.querySelector('.empty')?.remove();
  let row = partial[role];
  if (!row) {
    row = document.createElement('div');
    row.className = `message ${role}`;
    row.innerHTML = `<b>${role === 'user' ? 'YOU' : 'JARVIS'}</b><p></p>`;
    transcript.append(row);
    partial[role] = row;
  }
  row.querySelector('p').textContent += text;
  transcript.scrollTop = transcript.scrollHeight;
}

function finishTurn() { partial = { user: null, assistant: null }; }

function floatToPcm16(input, inputRate, outputRate = 16000) {
  const ratio = inputRate / outputRate;
  const length = Math.round(input.length / ratio);
  const output = new Int16Array(length);
  for (let i = 0; i < length; i++) {
    const start = Math.round(i * ratio), end = Math.round((i + 1) * ratio);
    let sum = 0, count = 0;
    for (let j = start; j < end && j < input.length; j++) { sum += input[j]; count++; }
    const sample = Math.max(-1, Math.min(1, sum / Math.max(1, count)));
    output[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
  }
  return output;
}

function toBase64(bytes) {
  let binary = '';
  const view = new Uint8Array(bytes.buffer);
  for (let i = 0; i < view.length; i += 0x8000) binary += String.fromCharCode(...view.subarray(i, i + 0x8000));
  return btoa(binary);
}

function playPcm(base64) {
  const binary = atob(base64), samples = new Int16Array(binary.length / 2);
  for (let i = 0; i < samples.length; i++) samples[i] = (binary.charCodeAt(i * 2) | binary.charCodeAt(i * 2 + 1) << 8) << 16 >> 16;
  const buffer = context.createBuffer(1, samples.length, 24000);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < samples.length; i++) data[i] = samples[i] / 32768;
  const node = context.createBufferSource();
  node.buffer = buffer; node.connect(context.destination);
  playbackAt = Math.max(context.currentTime, playbackAt);
  node.start(playbackAt); playbackAt += buffer.duration;
  setMode('speaking');
}

async function start() {
  toggle.disabled = true; setStatus('CONNECTING');
  try {
    context = new AudioContext();
    await context.resume();
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }, video: false });
    const protocol = location.protocol === 'https:' ? 'wss' : 'ws';
    const currentSocket = socket = new WebSocket(`${protocol}://${location.host}/live`);
    connectionTimer = setTimeout(() => {
      if (socket === currentSocket && !active) {
        showError('Live server did not respond. Start it with npm start inside the v folder.');
        stop('ERROR');
      }
    }, 10000);
    currentSocket.addEventListener('message', ({ data }) => handle(JSON.parse(data)));
    currentSocket.addEventListener('close', () => {
      if (socket !== currentSocket) return;
      clearTimeout(connectionTimer);
      if (!active) showError('Live server disconnected before Gemini became ready.');
      stop('DISCONNECTED');
    });
    currentSocket.addEventListener('error', () => showError('WebSocket connection failed. Is the Live server running on this address?'));
    source = context.createMediaStreamSource(stream);
    processor = context.createScriptProcessor(4096, 1, 1);
    processor.onaudioprocess = ({ inputBuffer }) => {
      if (socket?.readyState === WebSocket.OPEN) {
        const pcm = floatToPcm16(inputBuffer.getChannelData(0), context.sampleRate);
        socket.send(JSON.stringify({ type: 'audio', data: toBase64(pcm) }));
      }
    };
    source.connect(processor); processor.connect(context.destination);
  } catch (error) { showError(error.message); stop('ERROR'); }
}

function handle(message) {
  if (message.type === 'ready') {
    clearTimeout(connectionTimer);
    active = true; toggle.disabled = false; $('#toggleText').textContent = 'SHUT DOWN'; textInput.disabled = false;
    setStatus('ONLINE', true); setMode('listening');
  } else if (message.type === 'audio') playPcm(message.data);
  else if (message.type === 'transcript') addTranscript(message.role, message.text);
  else if (message.type === 'turnComplete') { finishTurn(); setMode('listening'); }
  else if (message.type === 'interrupted') { playbackAt = context.currentTime; setMode('listening'); }
  else if (message.type === 'error') { showError(message.message); stop('ERROR'); }
  else if (message.type === 'status') { showError(message.message); stop('DISCONNECTED'); }
}

function showError(message) {
  finishTurn(); addTranscript('assistant', `System error: ${message}`); finishTurn();
  setStatus('ERROR');
}

function stop(label = 'OFFLINE') {
  clearTimeout(connectionTimer); connectionTimer = null;
  active = false; processor?.disconnect(); source?.disconnect(); stream?.getTracks().forEach(t => t.stop());
  if (socket?.readyState === WebSocket.OPEN) socket.close();
  context?.close(); socket = context = stream = source = processor = null; playbackAt = 0;
  toggle.disabled = false; $('#toggleText').textContent = 'INITIALIZE'; textInput.disabled = true;
  setStatus(label); setMode('idle'); finishTurn();
}

toggle.addEventListener('click', () => active ? stop() : start());
orb.addEventListener('click', () => toggle.click());
$('#textForm').addEventListener('submit', (event) => {
  event.preventDefault(); const text = textInput.value.trim();
  if (!text || socket?.readyState !== WebSocket.OPEN) return;
  finishTurn(); addTranscript('user', text); finishTurn(); socket.send(JSON.stringify({ type: 'text', text })); textInput.value = '';
});
$('#clear').addEventListener('click', () => { transcript.innerHTML = '<p class="empty">No transmissions yet.</p>'; finishTurn(); });
window.addEventListener('beforeunload', () => socket?.close());
