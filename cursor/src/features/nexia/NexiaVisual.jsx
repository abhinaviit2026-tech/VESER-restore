import { useEffect, useRef, useState } from 'react';
import { nexiaScene } from './scene.js';
import { startupLook } from '../startupLook.js';
import './nexia.css';

const modes = { idle: 0, listening: 1, thinking: 2, speaking: 3 };

export default function NexiaVisual({ voiceState = 'idle', amplitude = 0, onActivate, preview = false,
  replayId = null, onIntroStart, onIntroComplete }) {
  const frame = useRef(null);
  const press = useRef(null);
  const [scene, setScene] = useState(null);

  useEffect(() => {
    if (!scene) return undefined;
    const status = scene.document.getElementById('status');
    if (!status) return undefined;
    const apply = () => {
      if (!status.hidden) return;
      scene.NexiaVoice?.setLevel(voiceState === 'speaking' ? Math.max(0, Math.min(1, amplitude)) : 0);
      const mode = modes[voiceState] ?? 0;
      if (scene.document.querySelector(`[data-state="${mode}"]`)?.getAttribute('aria-pressed') !== 'true') {
        scene.NexiaVoice?.setState(mode);
      }
    };
    apply();
    const observer = new MutationObserver(apply);
    observer.observe(status, { attributeFilter: ['hidden'] });
    return () => observer.disconnect();
  }, [scene, voiceState, amplitude]);

  useEffect(() => {
    if (!scene) return undefined;
    const doc = scene.document;
    const status = doc.getElementById('status');
    const progress = doc.getElementById('introProgress');
    const fallback = doc.getElementById('fallback');
    const onStart = () => {
      const startedAt = scene.NexiaVoice?.introStartedAt;
      if (!preview && startedAt) onIntroStart?.(replayId, 'nexia', startedAt);
    };
    let initiated = false;
    let lookedAround = false;
    let stopLook;
    const observer = new MutationObserver(updateIntro);
    function updateIntro() {
      if (status.hidden && !initiated) {
        initiated = true;
        if (preview) doc.getElementById('skip').click();
        else if (replayId) {
          progress.value = 0;
          doc.getElementById('replay').click();
        }
      }
      if (progress.value >= 8 || fallback.style.display === 'block') {
        if (!preview && fallback.style.display === 'block') {
          onIntroStart?.(replayId, 'nexia', performance.timeOrigin + performance.now());
        }
        observer.disconnect();
        onIntroComplete?.(replayId);
      }
      if (initiated && !preview && !lookedAround && progress.value >= 5 && progress.value < 8) {
        lookedAround = true;
        stopLook = startupLook(doc.getElementById('screen'), 0.285);
      }
    }
    observer.observe(status, { attributeFilter: ['hidden'] });
    observer.observe(progress, { attributeFilter: ['value'] });
    observer.observe(fallback, { attributeFilter: ['style'] });
    scene.addEventListener('nexia:intro-started', onStart);
    updateIntro();
    if (!replayId) onStart();
    return () => {
      scene.removeEventListener('nexia:intro-started', onStart);
      observer.disconnect();
      stopLook?.();
    };
  }, [scene, preview, replayId, onIntroStart, onIntroComplete]);

  function forwardPointer(event, type) {
    if (!scene) return;
    const rect = frame.current.getBoundingClientRect();
    scene.document.getElementById('screen')?.dispatchEvent(new scene.PointerEvent(type, {
      clientX: event.clientX - rect.left,
      clientY: event.clientY - rect.top,
      pointerType: event.pointerType,
    }));
  }

  return (
    <div className="nexia-stage" data-home-visual="nexia">
      <iframe ref={frame} className="nexia-frame" srcDoc={nexiaScene} title="Nexia voice visual"
        tabIndex={-1} onLoad={() => setScene(frame.current.contentWindow)} />
      {onActivate && <button type="button" className="nexia-activate home-visual"
        aria-label={voiceState === 'idle' ? 'Start Gemini Live voice' : 'Stop Gemini Live voice'}
        onPointerDown={event => {
          press.current = [event.clientX, event.clientY];
          forwardPointer(event, 'pointerdown');
        }}
        onPointerMove={event => forwardPointer(event, 'pointermove')}
        onPointerLeave={event => forwardPointer(event, 'pointerleave')}
        onClick={event => {
          const start = press.current;
          press.current = null;
          if (!event.detail || !start || Math.hypot(event.clientX - start[0], event.clientY - start[1]) <= 8) {
            onActivate();
          }
        }} />}
    </div>
  );
}
