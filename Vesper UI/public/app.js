const $ = s => document.querySelector(s);
const toggle = $('#toggle'), orb = $('#orb'), transcript = $('#transcript'), textInput = $('#textInput');
let socket, context, stream, source, processor, active = false, starting = false;
let partial = { user: null, assistant: null }, scheduledSources = new Set(), playbackAt = 0, playbackEpoch = 0, speaking = false, thinking = false, receivedAllAudio = false, voiceFrames = 0, lastInterrupt = 0;
let serverConfigured = false;
fetch('/health').then(response => response.json()).then(status => {
  serverConfigured = Boolean(status.configured);
  if (serverConfigured) $('#settingsStatus').textContent = 'Saved local credentials loaded. These fields can override them for one session.';
}).catch(() => {});

function setStatus(text, online = false) { $('#status').textContent = text; $('.connection').classList.toggle('online', online); }
function setMode(mode) {
  orb.classList.toggle('active', mode === 'listening'); orb.classList.toggle('speaking', mode === 'speaking');
  $('#eyebrow').textContent = mode === 'speaking' ? 'VESPER RESPONDING' : mode === 'thinking' ? 'FORMING RESPONSE' : mode === 'listening' ? 'LISTENING · SPEAK NATURALLY' : 'VOICE INTERFACE STANDBY';
  $('#headline').textContent = mode === 'speaking' ? 'Speaking.' : mode === 'thinking' ? 'One moment.' : mode === 'listening' ? 'I’m listening.' : 'Ready when you are.';
}
function addTranscript(role, text, fresh = false) {
  transcript.querySelector('.empty')?.remove(); if (fresh) partial[role] = null;
  let row = partial[role];
  if (!row) { row = document.createElement('div'); row.className = `message ${role}`; row.innerHTML = `<b>${role === 'user' ? 'YOU' : 'VESPER'}</b><p></p>`; transcript.append(row); partial[role] = row; }
  row.querySelector('p').textContent += text; transcript.scrollTop = transcript.scrollHeight;
}
function stopPlayback() {
  playbackEpoch++;
  for (const source of scheduledSources) { try { source.stop(); } catch {} }
  scheduledSources.clear(); playbackAt = 0; speaking = thinking = receivedAllAudio = false;
  if (active) setMode('listening');
}
function playPcm(base64, sampleRate = 24000) {
  if (!context || !active) return;
  const binary = atob(base64);
  const samples = binary.length >> 1;
  if (!samples) return;
  const buffer = context.createBuffer(1, samples, sampleRate);
  const channel = buffer.getChannelData(0);
  for (let i = 0; i < samples; i++) {
    const value = binary.charCodeAt(i * 2) | (binary.charCodeAt(i * 2 + 1) << 8);
    channel[i] = (value > 32767 ? value - 65536 : value) / 32768;
  }
  const node = context.createBufferSource();
  node.buffer = buffer; node.connect(context.destination);
  const epoch = playbackEpoch;
  scheduledSources.add(node);
  node.onended = () => {
    if (epoch !== playbackEpoch) return;
    scheduledSources.delete(node);
    if (!scheduledSources.size) {
      speaking = false; thinking = !receivedAllAudio;
      setMode(thinking ? 'thinking' : 'listening');
    }
  };
  playbackAt = Math.max(context.currentTime + 0.025, playbackAt);
  node.start(playbackAt);
  playbackAt += buffer.duration;
  speaking = true; thinking = false; setMode('speaking');
}
function floatToPcm16(input, inputRate) {
  const ratio = inputRate / 16000, output = new Int16Array(Math.round(input.length / ratio));
  for (let i = 0; i < output.length; i++) { const start = Math.round(i * ratio), end = Math.round((i + 1) * ratio); let sum = 0, count = 0; for (let j = start; j < end && j < input.length; j++) { sum += input[j]; count++; } const sample = Math.max(-1, Math.min(1, sum / Math.max(1, count))); output[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff; }
  return output;
}
function toBase64(pcm) { let binary = ''; const view = new Uint8Array(pcm.buffer); for (let i = 0; i < view.length; i += 0x8000) binary += String.fromCharCode(...view.subarray(i, i + 0x8000)); return btoa(binary); }
async function start() {
  const geminiKey = $('#geminiKey').value.trim(), fishKey = $('#fishKey').value.trim(), voiceId = $('#voiceId').value.trim();
  if (!serverConfigured && (!geminiKey || !fishKey || !voiceId)) { showError('Enter Gemini API key, Fish Audio API key, and Fish voice ID.'); return; }
  $('#error').hidden = true; starting = true; toggle.disabled = true; setStatus('CONNECTING');
  try {
    context = new AudioContext(); await context.resume();
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }, video: false });
    socket = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/live`);
    socket.onopen = () => socket.send(JSON.stringify({ type: 'init', geminiKey, fishKey, voiceId }));
    socket.onmessage = ({ data }) => handle(JSON.parse(data));
    socket.onclose = () => { if (active || starting) { showError('Connection closed. Check your keys and server.'); stop('DISCONNECTED'); } };
    socket.onerror = () => showError('Could not connect to local VESPER server.');
    source = context.createMediaStreamSource(stream); processor = context.createScriptProcessor(1024, 1, 1);
    processor.onaudioprocess = ({ inputBuffer }) => {
      if (socket?.readyState !== WebSocket.OPEN || !active) return;
      const samples = inputBuffer.getChannelData(0); let power = 0; for (const sample of samples) power += sample * sample;
      voiceFrames = Math.sqrt(power / samples.length) > 0.035 ? voiceFrames + 1 : 0;
      if ((speaking || thinking) && voiceFrames >= 3 && Date.now() - lastInterrupt > 900) { lastInterrupt = Date.now(); stopPlayback(); socket.send(JSON.stringify({ type: 'interrupt' })); }
      socket.send(JSON.stringify({ type: 'audio', data: toBase64(floatToPcm16(samples, context.sampleRate)) }));
    };
    source.connect(processor); processor.connect(context.destination);
  } catch (error) { showError(error.message); stop('ERROR'); }
}
function handle(message) {
  if (message.type === 'ready') { starting = false; active = true; toggle.disabled = false; $('#toggleText').textContent = 'SHUT DOWN'; textInput.disabled = false; setStatus('ONLINE', true); setMode('listening'); }
  else if (message.type === 'thinking') { thinking = true; setMode('thinking'); }
  else if (message.type === 'audio') playPcm(message.data, message.sampleRate);
  else if (message.type === 'transcript') addTranscript(message.role, message.text, message.fresh);
  else if (message.type === 'turnComplete') { partial = { user: null, assistant: null }; receivedAllAudio = true; if (!scheduledSources.size) { speaking = thinking = false; setMode('listening'); } }
  else if (message.type === 'interrupted') { stopPlayback(); partial = { user: null, assistant: null }; }
  else if (message.type === 'error') showError(message.message);
}
function showError(message) { $('#error').textContent = message; $('#error').hidden = false; setStatus('ERROR'); }
function stop(label = 'OFFLINE') {
  starting = active = false; stopPlayback(); processor?.disconnect(); source?.disconnect(); stream?.getTracks().forEach(t => t.stop());
  if (socket?.readyState === WebSocket.OPEN) socket.close(); context?.close(); socket = context = stream = source = processor = null;
  toggle.disabled = false; $('#toggleText').textContent = 'INITIALIZE'; textInput.disabled = true; setStatus(label); setMode('idle'); partial = { user: null, assistant: null };
}
toggle.addEventListener('click', () => active ? stop() : start());
orb.addEventListener('click', () => toggle.click());
orb.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); toggle.click(); } });
$('#textForm').addEventListener('submit', event => { event.preventDefault(); const text = textInput.value.trim(); if (!text || socket?.readyState !== WebSocket.OPEN) return; stopPlayback(); socket.send(JSON.stringify({ type: 'text', text })); textInput.value = ''; });
$('#clear').addEventListener('click', () => { transcript.innerHTML = '<p class="empty">No transmissions yet.</p>'; partial = { user: null, assistant: null }; });
window.addEventListener('beforeunload', () => socket?.close());
