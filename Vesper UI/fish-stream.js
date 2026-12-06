import { WebSocket } from 'ws';
import { encode, decode } from '@msgpack/msgpack';

export class FishStream {
  constructor({ apiKey, voiceId, model, onAudio }) {
    this.cancelled = false;
    this.settled = false;
    this.socket = new WebSocket('wss://api.fish.audio/v1/tts/live', {
      headers: { Authorization: `Bearer ${apiKey}`, model }
    });
    this.ready = new Promise((resolve, reject) => { this.resolveReady = resolve; this.rejectReady = reject; });
    this.finished = new Promise((resolve, reject) => { this.resolveFinished = resolve; this.rejectFinished = reject; });
    // A cancelled turn may not await either promise.
    this.ready.catch(() => {});
    this.finished.catch(() => {});

    this.socket.on('open', () => {
      this.socket.send(encode({
        event: 'start',
        request: { text: '', reference_id: voiceId, format: 'pcm', sample_rate: 24000, latency: 'low', min_chunk_length: 0 }
      }));
      this.resolveReady();
    });
    this.socket.on('message', raw => {
      try {
        const event = decode(raw);
        if (event.event === 'audio' && !this.cancelled) onAudio(Buffer.from(event.audio));
        if (event.event === 'finish') {
          this.settled = true;
          if (event.reason === 'stop') this.resolveFinished();
          else this.rejectFinished(new Error('Fish Audio synthesis failed.'));
          this.socket.close();
        }
      } catch (error) { this.fail(error); }
    });
    this.socket.on('unexpected-response', (_request, response) => this.fail(new Error(`Fish Audio connection HTTP ${response.statusCode}`)));
    this.socket.on('error', error => this.fail(new Error(`Fish Audio connection failed: ${error.code || error.name}`)));
    this.socket.on('close', () => { if (!this.settled) this.fail(new Error('Fish Audio stream closed early.')); });
  }

  fail(error) {
    if (this.settled) return;
    this.settled = true;
    this.rejectReady(error);
    this.rejectFinished(error);
    if (this.socket.readyState === WebSocket.OPEN) this.socket.close();
  }

  async sendText(text) {
    await this.ready;
    if (this.cancelled) return;
    this.socket.send(encode({ event: 'text', text: `${text} ` }));
    this.socket.send(encode({ event: 'flush' }));
  }

  async finish() {
    await this.ready;
    if (this.cancelled) return;
    this.socket.send(encode({ event: 'stop' }));
    await this.finished;
  }

  cancel() {
    if (this.cancelled) return;
    this.cancelled = true;
    this.fail(new Error('Fish Audio stream cancelled.'));
    this.socket.terminate();
  }
}
