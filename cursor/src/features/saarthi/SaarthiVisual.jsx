import { useEffect, useRef, useState } from 'react';
import { startRenderer } from './renderer.js';
import { bodyUrl, nebulaUrl } from './particles.js';
import { startupLook } from '../startupLook.js';
import './saarthi.css';

export default function SaarthiVisual({ voiceState = 'idle', amplitude = 0, onActivate,
  preview = false, replayId = null, onIntroStart, onIntroComplete }) {
  const canvas = useRef(null);
  const gesture = useRef(null);
  const stopLook = useRef(null);
  const input = useRef({ mode: 'idle', amplitude: 0, pointer: [0, 0], hover: false, pulse: 0, preview });
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    input.current.mode = voiceState;
    input.current.amplitude = Math.max(0, Math.min(1, Number(amplitude) || 0));
  }, [voiceState, amplitude]);

  useEffect(() => {
    input.current.replayId = replayId;
    input.current.onIntroStart = (id, time) => {
      if (!preview) onIntroStart?.(id, 'saarthi', time);
    };
    if (preview) stopLook.current?.();
    input.current.onIntroComplete = id => {
      if (!preview && canvas.current) {
        stopLook.current?.();
        stopLook.current = startupLook(canvas.current);
      }
      onIntroComplete?.(id);
    };
    if (failed) {
      input.current.onIntroStart(replayId, performance.timeOrigin + performance.now());
      onIntroComplete?.(replayId);
    }
  }, [replayId, onIntroStart, onIntroComplete, failed, preview]);

  useEffect(() => () => stopLook.current?.(), []);

  useEffect(() => {
    const controller = new AbortController();
    const handleError = (error) => {
      if (controller.signal.aborted) return;
      console.warn('Saarthi visual fell back to its artwork:', error);
      setFailed(true);
    };
    startRenderer(canvas.current, input.current, controller.signal, handleError).catch(handleError);
    return () => controller.abort();
  }, []);

  function move(event) {
    const rect = event.currentTarget.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    input.current.pointer = [
      2 * (event.clientX - rect.left) / rect.width - 1,
      1 - 2 * (event.clientY - rect.top) / rect.height,
    ];
    input.current.hover = true;
    const press = gesture.current;
    if (press?.id === event.pointerId && Math.hypot(event.clientX - press.x, event.clientY - press.y) > 8) {
      press.dragged = true;
    }
  }

  return (
    <div
      className="saarthi-stage"
      onPointerMove={move}
      onPointerDown={(event) => {
        if (!onActivate || !event.isPrimary || event.button !== 0) return;
        gesture.current = { id: event.pointerId, x: event.clientX, y: event.clientY, dragged: false };
        event.target.setPointerCapture(event.pointerId);
        move(event);
      }}
      onPointerLeave={() => { input.current.hover = false; }}
      onPointerUp={(event) => {
        if (event.pointerType !== 'mouse') input.current.hover = false;
      }}
      onPointerCancel={() => {
        input.current.hover = false;
        gesture.current = null;
      }}
    >
      <canvas ref={canvas} className="saarthi-canvas" hidden={failed} aria-hidden="true" />
      {failed && (
        <div className="saarthi-artwork" style={{ backgroundImage: `url("${nebulaUrl}")` }}>
          <img src={bodyUrl} alt="" draggable={false} />
        </div>
      )}
      {onActivate && (
        <button
          className="saarthi-activate home-visual"
          data-home-visual="saarthi"
          type="button"
          aria-label={voiceState === 'idle' ? 'Start Vesper voice' : 'Stop Vesper voice'}
          onClick={(event) => {
            const dragged = event.detail > 0 && gesture.current?.dragged;
            gesture.current = null;
            if (dragged) return;
            input.current.pulse++;
            onActivate();
          }}
        />
      )}
    </div>
  );
}
