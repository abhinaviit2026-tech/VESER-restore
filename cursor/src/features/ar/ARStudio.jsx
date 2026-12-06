import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import ARScene from './ARScene.jsx';
import { AnchorStabilizer, AutoSideOwnership, solveAnchor } from './arMath.js';
import { applyWearableFit, resolveWearableProfile } from './wearableFit.js';
import {
  downloadSketchfabAsset,
  looksLikeSketchfab,
  prepareLocalAsset,
  prepareRemoteAsset,
} from './arModelLoader.js';
import { useVesper } from '../../VesperContext.jsx';
import './arStudio.css';

const DEFAULT_ADJUSTMENTS = { x: 0, y: 0, z: 0, scale: 1, rx: 0, ry: 0, rz: 0 };
const TARGETS = [
  ['wrist', 'Wrist'],
  ['hand', 'Hand'],
  ['arm', 'Arm'],
  ['chest', 'Chest'],
  ['head', 'Head'],
];
const FIT_MODES = [
  ['auto', 'Auto'],
  ['gauntlet', 'Gauntlet'],
  ['helmet', 'Helmet'],
  ['suit', 'Suit'],
];

const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

function RangeControl({ label, value, min, max, step, unit = '', onChange }) {
  return (
    <label className="ar-range">
      <span>{label}<b>{Number(value).toFixed(step < 0.1 ? 2 : 0)}{unit}</b></span>
      <input
        type="range"
        value={value}
        min={min}
        max={max}
        step={step}
        onChange={(event) => onChange(Number(event.target.value))}
      />
    </label>
  );
}

export default function ARStudio() {
  const { request, connected } = useVesper();
  const videoRef = useRef(null);
  const matteRef = useRef(null);
  const stageRef = useRef(null);
  const uploadRef = useRef(null);
  const streamRef = useRef(null);
  const workerRef = useRef(null);
  const workerBusy = useRef(false);
  const cameraRequest = useRef(0);
  const cameraStarting = useRef(false);
  const animationFrame = useRef(0);
  const lastFrameAt = useRef(0);
  const latestMask = useRef(null);
  const maskCache = useRef({ source: null, canvas: null });
  const latestResult = useRef(null);
  const stabilizer = useRef(new AnchorStabilizer());
  const autoSideOwnership = useRef(new AutoSideOwnership());
  const transformRef = useRef({ valid: false, rawResult: null });
  const settingsRef = useRef({});
  const lastGoodAt = useRef(0);
  const statsClock = useRef({ at: performance.now(), frames: 0 });
  const pointers = useRef(new Map());
  const gesture = useRef(null);

  const [target, setTarget] = useState('wrist');
  const [side, setSide] = useState('auto');
  const [fitMode, setFitMode] = useState('auto');
  const [mirror, setMirror] = useState(true);
  const [occlusion, setOcclusion] = useState(true);
  const [freeze, setFreeze] = useState(false);
  const [cameraFacing, setCameraFacing] = useState('user');
  const [cameraActive, setCameraActive] = useState(false);
  const [engine, setEngine] = useState({ ready: false, delegate: 'loading' });
  const [status, setStatus] = useState('Initializing neural tracking…');
  const [error, setError] = useState('');
  const [source, setSource] = useState('');
  const [asset, setAsset] = useState(null);
  const [modelInfo, setModelInfo] = useState(null);
  const [progress, setProgress] = useState(0);
  const [importing, setImporting] = useState(false);
  const [capabilities, setCapabilities] = useState(null);
  const [adjustments, setAdjustments] = useState(DEFAULT_ADJUSTMENTS);
  const [stats, setStats] = useState({ fps: 0, inference: 0, confidence: 0, tracking: false });

  const fitProfile = useMemo(
    () => resolveWearableProfile(
      fitMode === 'manual' ? 'prop' : fitMode,
      asset?.meta,
      modelInfo,
    ),
    [asset?.meta, fitMode, modelInfo],
  );
  const trackingTarget = fitMode === 'manual' ? target : fitProfile.target;

  settingsRef.current = {
    target: trackingTarget,
    side,
    mirror,
    occlusion,
    freeze,
    adjustments,
    fitProfile,
    modelInfo,
  };

  const clearMatte = useCallback(() => {
    const canvas = matteRef.current;
    if (canvas) canvas.getContext('2d')?.clearRect(0, 0, canvas.width, canvas.height);
  }, []);

  const renderMatte = useCallback((anchor) => {
    const canvas = matteRef.current;
    const video = videoRef.current;
    const mask = latestMask.current;
    if (
      !canvas
      || !video
      || !mask
      || !mask.rgba
      || !settingsRef.current.occlusion
    ) {
      clearMatte();
      return;
    }
    const { width, height, rgba } = mask;
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    if (maskCache.current.source !== mask) {
      const cachedCanvas = maskCache.current.canvas || document.createElement('canvas');
      cachedCanvas.width = width;
      cachedCanvas.height = height;
      const cachedContext = cachedCanvas.getContext('2d');
      cachedContext.putImageData(new ImageData(rgba, width, height), 0, 0);
      maskCache.current = { source: mask, canvas: cachedCanvas };
    }
    const context = canvas.getContext('2d');
    context.save();
    context.globalCompositeOperation = 'source-over';
    context.clearRect(0, 0, width, height);
    context.drawImage(video, 0, 0, width, height);
    context.globalCompositeOperation = 'destination-in';
    context.drawImage(maskCache.current.canvas, 0, 0, width, height);
    context.globalCompositeOperation = 'source-over';

    const fitKind = settingsRef.current.fitProfile?.kind;
    const result = latestResult.current;
    const pose = result?.poseLandmarks?.[0];
    const isPoint = (point) => point
      && Number.isFinite(point.x)
      && Number.isFinite(point.y)
      && (point.visibility ?? 1) > 0.3;
    const canvasPoint = (point) => ({ x: point.x * width, y: point.y * height });

    if (fitKind === 'suit') {
      // A full person matte would hide the suit itself. Keep only exposed
      // face/hands as foreground occluders. Turning Occlusion off produces a
      // fully closed helmet/glove suit.
      if (!pose?.length) {
        context.clearRect(0, 0, width, height);
        context.restore();
        return;
      }
      const leftShoulder = isPoint(pose[11]) ? canvasPoint(pose[11]) : null;
      const rightShoulder = isPoint(pose[12]) ? canvasPoint(pose[12]) : null;
      const shoulderSpan = leftShoulder && rightShoulder
        ? Math.hypot(leftShoulder.x - rightShoulder.x, leftShoulder.y - rightShoulder.y)
        : width * 0.22;
      let shapes = 0;
      context.globalCompositeOperation = 'destination-in';
      context.fillStyle = '#fff';
      context.beginPath();

      const facePoints = [pose[0], pose[7], pose[8]].filter(isPoint).map(canvasPoint);
      if (facePoints.length) {
        const face = facePoints.reduce(
          (sum, point) => ({ x: sum.x + point.x, y: sum.y + point.y }),
          { x: 0, y: 0 },
        );
        face.x /= facePoints.length;
        face.y /= facePoints.length;
        const earSpan = isPoint(pose[7]) && isPoint(pose[8])
          ? Math.hypot(
            (pose[7].x - pose[8].x) * width,
            (pose[7].y - pose[8].y) * height,
          )
          : shoulderSpan * 0.34;
        const radius = Math.max(8, earSpan * 0.82);
        context.ellipse(face.x, face.y, radius, radius * 1.18, 0, 0, Math.PI * 2);
        shapes += 1;
      }
      [pose[15], pose[16]].filter(isPoint).map(canvasPoint).forEach((hand) => {
        const radius = Math.max(5, shoulderSpan * 0.11);
        context.ellipse(hand.x, hand.y, radius, radius * 1.1, 0, 0, Math.PI * 2);
        shapes += 1;
      });
      if (shapes) context.fill();
      else context.clearRect(0, 0, width, height);
      context.restore();
      return;
    }

    if (anchor) {
      const radiusFactor = settingsRef.current.fitProfile?.revealRadius
        || (settingsRef.current.target === 'chest' ? 0.2 : settingsRef.current.target === 'head' ? 0.16 : 0.11);
      const radius = Math.max(20, width * radiusFactor);
      const x = anchor.x * width;
      const y = anchor.y * height;
      const gradient = context.createRadialGradient(x, y, radius * 0.35, x, y, radius);
      gradient.addColorStop(0, 'rgba(0,0,0,1)');
      gradient.addColorStop(0.65, 'rgba(0,0,0,.96)');
      gradient.addColorStop(1, 'rgba(0,0,0,0)');
      context.globalCompositeOperation = 'destination-out';
      context.fillStyle = gradient;
      context.beginPath();
      context.ellipse(x, y, radius, radius * 1.1, 0, 0, Math.PI * 2);
      context.fill();
    }

    if (fitKind === 'helmet') {
      const face = result?.faceLandmarks?.[0];
      if (face?.length > 454 && [1, 10, 152, 234, 454].every((index) => isPoint(face[index]))) {
        const left = canvasPoint(face[234]);
        const right = canvasPoint(face[454]);
        const top = canvasPoint(face[10]);
        const chin = canvasPoint(face[152]);
        const center = canvasPoint(face[1]);
        const radiusX = Math.max(5, Math.hypot(right.x - left.x, right.y - left.y) * 0.48);
        const radiusY = Math.max(7, Math.hypot(chin.x - top.x, chin.y - top.y) * 0.48);
        context.save();
        context.globalCompositeOperation = 'source-over';
        context.beginPath();
        context.ellipse(center.x, center.y, radiusX, radiusY, 0, 0, Math.PI * 2);
        context.clip();
        context.drawImage(video, 0, 0, width, height);
        context.restore();
      }
    }

    if (fitKind === 'gauntlet' && anchor && result?.handLandmarks?.length) {
      const hand = result.handLandmarks
        .filter((landmarks) => landmarks?.[0])
        .map((landmarks) => ({
          landmarks,
          distance: Math.hypot(landmarks[0].x - anchor.x, landmarks[0].y - anchor.y),
        }))
        .sort((a, b) => a.distance - b.distance)[0]?.landmarks;
      const wrist = hand?.[0];
      if (wrist) {
        const handWidth = hand[5] && hand[17]
          ? Math.hypot((hand[5].x - hand[17].x) * width, (hand[5].y - hand[17].y) * height)
          : width * 0.035;
        // Restore only finger pixels that MediaPipe estimates are physically
        // closer to the camera than the wrist/gauntlet plane.
        const closerFingerPoints = [3, 4, 7, 8, 11, 12, 15, 16, 19, 20]
          .map((index) => hand[index])
          .filter((point) => isPoint(point) && (point.z ?? 0) < (wrist.z ?? 0) - 0.012);
        if (closerFingerPoints.length) {
          const radius = Math.max(2, handWidth * 0.17);
          context.save();
          context.globalCompositeOperation = 'source-over';
          context.beginPath();
          closerFingerPoints.map(canvasPoint).forEach((point) => {
            context.moveTo(point.x + radius, point.y);
            context.arc(point.x, point.y, radius, 0, Math.PI * 2);
          });
          context.clip();
          context.drawImage(video, 0, 0, width, height);
          context.restore();
        }
      }
    }
    context.restore();
  }, [clearMatte]);

  useEffect(() => {
    const worker = new Worker(new URL('./arWorker.js', import.meta.url), { type: 'module' });
    workerRef.current = worker;
    worker.onmessage = ({ data }) => {
      if (data.type === 'ready') {
        setEngine({ ready: true, delegate: data.delegate });
        setStatus(`Neural engine online · ${data.delegate}`);
        return;
      }
      if (data.type === 'fatal') {
        workerBusy.current = false;
        setError(data.message);
        setStatus('Tracking engine unavailable');
        return;
      }
      if (data.type === 'frame-error') {
        workerBusy.current = false;
        setError(data.message);
        return;
      }
      if (data.type !== 'result') return;
      workerBusy.current = false;

      const rect = stageRef.current?.getBoundingClientRect();
      const video = videoRef.current;
      const projection = rect ? {
        stageWidth: rect.width,
        stageHeight: rect.height,
        videoWidth: video?.videoWidth || rect.width,
        videoHeight: video?.videoHeight || rect.height,
      } : 16 / 9;
      const current = settingsRef.current;
      const keepFrozenPose = current.freeze && transformRef.current.valid;
      if (!keepFrozenPose) {
        latestResult.current = data;
        if (data.mask?.rgba) latestMask.current = data.mask;
      }
      const solveSide = current.target === 'gauntlet'
        ? autoSideOwnership.current.requested(current.side)
        : current.side;
      const rawAnchor = keepFrozenPose
        ? null
        : solveAnchor(data, current.target, solveSide, projection, current.mirror);
      if (!keepFrozenPose && current.target === 'gauntlet') {
        autoSideOwnership.current.observe(rawAnchor, current.side);
      }
      const anchor = keepFrozenPose
        ? null
        : applyWearableFit(rawAnchor, current.fitProfile, current.modelInfo);
      let next = transformRef.current;
      if (!current.freeze) {
        if (anchor?.confidence >= 0.35) {
          next = stabilizer.current.update(anchor, data.timestamp, data.inferenceMs);
          lastGoodAt.current = performance.now();
        } else if (performance.now() - lastGoodAt.current > 260) {
          stabilizer.current.reset();
          lastGoodAt.current = 0;
          next = { ...transformRef.current, valid: false };
        }
      }
      transformRef.current = {
        ...next,
        rawResult: keepFrozenPose ? transformRef.current.rawResult : data,
        projection: keepFrozenPose ? transformRef.current.projection : projection,
        selectedSide: keepFrozenPose
          ? transformRef.current.selectedSide
          : (anchor?.selectedSide || current.side),
        fitKind: current.fitProfile?.kind || 'prop',
        frozen: current.freeze,
      };
      if (!keepFrozenPose) renderMatte(anchor?.rawAnchor);

      const clock = statsClock.current;
      clock.frames += 1;
      const elapsed = performance.now() - clock.at;
      if (elapsed >= 400) {
        const fps = clock.frames * 1000 / elapsed;
        clock.frames = 0;
        clock.at = performance.now();
        setStats({
          fps,
          inference: data.inferenceMs,
          confidence: keepFrozenPose
            ? (transformRef.current.confidence || 0)
            : (anchor?.confidence || 0),
          tracking: Boolean(transformRef.current.valid),
          side: transformRef.current.selectedSide || current.side,
        });
      }
    };
    return () => {
      worker.terminate();
      workerRef.current = null;
    };
  }, [renderMatte]);

  useEffect(() => {
    workerRef.current?.postMessage({ type: 'config', target: trackingTarget });
    stabilizer.current.reset();
    autoSideOwnership.current.reset();
    transformRef.current = { valid: false, rawResult: latestResult.current };
    lastGoodAt.current = 0;
  }, [trackingTarget, side, mirror]);

  useEffect(() => {
    if (!asset || fitMode === 'manual') return;
    setAdjustments(DEFAULT_ADJUSTMENTS);
    stabilizer.current.reset();
  }, [asset, fitMode, fitProfile.kind]);

  const stopCamera = useCallback((invalidatePending = true) => {
    if (invalidatePending) {
      cameraRequest.current += 1;
      cameraStarting.current = false;
    }
    cancelAnimationFrame(animationFrame.current);
    animationFrame.current = 0;
    workerBusy.current = false;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
    latestMask.current = null;
    maskCache.current.source = null;
    setCameraActive(false);
    transformRef.current = { valid: false, rawResult: null };
    clearMatte();
  }, [clearMatte]);

  const startFramePump = useCallback(() => {
    cancelAnimationFrame(animationFrame.current);
    const pump = async (now) => {
      const video = videoRef.current;
      if (
        engine.ready
        && video?.readyState >= 2
        && !workerBusy.current
        && now - lastFrameAt.current >= 30
      ) {
        workerBusy.current = true;
        lastFrameAt.current = now;
        try {
          let frame;
          try {
            const videoAspect = video.videoWidth / Math.max(1, video.videoHeight);
            frame = await createImageBitmap(video, {
              resizeWidth: 640,
              resizeHeight: Math.round(640 / videoAspect),
              resizeQuality: 'high',
            });
          } catch {
            frame = await createImageBitmap(video);
          }
          workerRef.current?.postMessage({ type: 'frame', frame, timestamp: now }, [frame]);
        } catch (frameError) {
          workerBusy.current = false;
          setError(frameError?.message || 'Could not read a camera frame.');
        }
      }
      animationFrame.current = requestAnimationFrame(pump);
    };
    animationFrame.current = requestAnimationFrame(pump);
  }, [engine.ready]);

  const startCamera = useCallback(async (facing = cameraFacing) => {
    const requestId = cameraRequest.current + 1;
    cameraRequest.current = requestId;
    cameraStarting.current = true;
    setError('');
    stopCamera(false);
    if (!navigator.mediaDevices?.getUserMedia) {
      cameraStarting.current = false;
      setError('This browser does not expose camera access.');
      return;
    }
    let acquiredStream = null;
    try {
      setStatus('Requesting camera access…');
      acquiredStream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: { ideal: facing },
          width: { ideal: 1280, min: 640 },
          height: { ideal: 720, min: 360 },
          frameRate: { ideal: 60, min: 15 },
        },
        audio: false,
      });
      if (cameraRequest.current !== requestId) {
        acquiredStream.getTracks().forEach((track) => track.stop());
        return;
      }
      streamRef.current = acquiredStream;
      const video = videoRef.current;
      if (!video) throw new Error('Camera preview is no longer available.');
      video.srcObject = acquiredStream;
      await video.play();
      if (cameraRequest.current !== requestId) {
        acquiredStream.getTracks().forEach((track) => track.stop());
        if (video.srcObject === acquiredStream) video.srcObject = null;
        return;
      }
      setCameraActive(true);
      setStatus('Camera live · acquiring body lock');
    } catch (cameraError) {
      acquiredStream?.getTracks().forEach((track) => track.stop());
      if (cameraRequest.current !== requestId) return;
      streamRef.current = null;
      if (videoRef.current?.srcObject === acquiredStream) videoRef.current.srcObject = null;
      setStatus('Camera permission required');
      setError(cameraError?.name === 'NotAllowedError'
        ? 'Camera permission was blocked. Allow camera access, then press Start camera.'
        : cameraError?.message || 'Camera could not start.');
    } finally {
      if (cameraRequest.current === requestId) cameraStarting.current = false;
    }
  }, [cameraFacing, stopCamera]);

  useEffect(() => {
    if (cameraActive && engine.ready) startFramePump();
    return () => cancelAnimationFrame(animationFrame.current);
  }, [cameraActive, engine.ready, startFramePump]);

  useEffect(() => {
    if (engine.ready && !cameraActive && !streamRef.current && !cameraStarting.current) {
      startCamera(cameraFacing);
    }
  }, [cameraActive, cameraFacing, engine.ready, startCamera]);

  useEffect(() => () => stopCamera(), [stopCamera]);
  useEffect(() => () => asset?.dispose(), [asset]);

  useEffect(() => {
    if (!connected) return;
    request('ar_capabilities').then(setCapabilities).catch(() => {});
  }, [connected, request]);

  const replaceAsset = useCallback((nextAsset) => {
    setAsset(nextAsset);
    setModelInfo(null);
    setFitMode('auto');
    setSide('auto');
    setAdjustments(DEFAULT_ADJUSTMENTS);
    setStatus(`Model staged · ${nextAsset.meta?.name || 'GLB/glTF'}`);
  }, []);

  const importModel = useCallback(async () => {
    if (!source.trim() || importing) return;
    setImporting(true);
    setProgress(0);
    setError('');
    setStatus('Resolving model source…');
    try {
      const nextAsset = looksLikeSketchfab(source)
        ? await downloadSketchfabAsset(request, source.trim(), (value) => {
          setProgress(value);
          setStatus(`Streaming licensed model · ${Math.round(value * 100)}%`);
        })
        : prepareRemoteAsset(source.trim());
      replaceAsset(nextAsset);
    } catch (importError) {
      setError(importError?.message || String(importError));
      setStatus('Model import failed');
    } finally {
      setImporting(false);
    }
  }, [importing, replaceAsset, request, source]);

  const importFiles = useCallback(async (files) => {
    if (!files?.length) return;
    setImporting(true);
    setError('');
    try {
      const nextAsset = await prepareLocalAsset(files);
      replaceAsset(nextAsset);
    } catch (fileError) {
      setError(fileError?.message || String(fileError));
    } finally {
      setImporting(false);
      if (uploadRef.current) uploadRef.current.value = '';
    }
  }, [replaceAsset]);

  const updateAdjustment = useCallback((key, value) => {
    setAdjustments((current) => ({ ...current, [key]: value }));
  }, []);

  const resetAlignment = useCallback(() => {
    setAdjustments(DEFAULT_ADJUSTMENTS);
    stabilizer.current.reset();
  }, []);

  const onPointerDown = useCallback((event) => {
    if (!asset) return;
    event.currentTarget.setPointerCapture?.(event.pointerId);
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (pointers.current.size === 1) {
      gesture.current = { kind: 'drag', x: event.clientX, y: event.clientY };
    } else if (pointers.current.size === 2) {
      const [a, b] = [...pointers.current.values()];
      gesture.current = {
        kind: 'pinch',
        distance: Math.hypot(a.x - b.x, a.y - b.y),
        scale: settingsRef.current.adjustments.scale,
      };
    }
  }, [asset]);

  const onPointerMove = useCallback((event) => {
    if (!pointers.current.has(event.pointerId) || !gesture.current) return;
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    const rect = stageRef.current?.getBoundingClientRect();
    if (!rect) return;
    if (gesture.current.kind === 'drag' && pointers.current.size === 1) {
      const dx = (event.clientX - gesture.current.x) * 2 / rect.height;
      const dy = (event.clientY - gesture.current.y) * 2 / rect.height;
      gesture.current.x = event.clientX;
      gesture.current.y = event.clientY;
      setAdjustments((current) => ({ ...current, x: current.x + dx, y: current.y - dy }));
    } else if (gesture.current.kind === 'pinch' && pointers.current.size >= 2) {
      const [a, b] = [...pointers.current.values()];
      const distance = Math.hypot(a.x - b.x, a.y - b.y);
      setAdjustments((current) => ({
        ...current,
        scale: clamp(gesture.current.scale * distance / Math.max(1, gesture.current.distance), 0.1, 4),
      }));
    }
  }, []);

  const onPointerUp = useCallback((event) => {
    pointers.current.delete(event.pointerId);
    if (!pointers.current.size) gesture.current = null;
  }, []);

  const capture = useCallback(() => {
    const stage = stageRef.current;
    const video = videoRef.current;
    if (!stage || !video?.videoWidth) return;
    const width = Math.min(1920, video.videoWidth);
    const height = Math.round(width * stage.clientHeight / Math.max(1, stage.clientWidth));
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext('2d');
    const drawCover = (source, flip = false) => {
      const sourceWidth = source.videoWidth || source.width;
      const sourceHeight = source.videoHeight || source.height;
      if (!sourceWidth || !sourceHeight) return;
      const sourceAspect = sourceWidth / sourceHeight;
      const targetAspect = width / height;
      let sx = 0;
      let sy = 0;
      let sw = sourceWidth;
      let sh = sourceHeight;
      if (sourceAspect > targetAspect) {
        sw = sourceHeight * targetAspect;
        sx = (sourceWidth - sw) * 0.5;
      } else {
        sh = sourceWidth / targetAspect;
        sy = (sourceHeight - sh) * 0.5;
      }
      context.save();
      if (flip) {
        context.translate(width, 0);
        context.scale(-1, 1);
      }
      context.drawImage(source, sx, sy, sw, sh, 0, 0, width, height);
      context.restore();
    };
    drawCover(video, mirror);
    const threeCanvas = stage.querySelector('canvas.ar-three');
    if (threeCanvas) drawCover(threeCanvas);
    if (occlusion && matteRef.current) {
      drawCover(matteRef.current, mirror);
    }
    const link = document.createElement('a');
    link.download = `vesper-ar-${Date.now()}.png`;
    link.href = canvas.toDataURL('image/png');
    link.click();
  }, [mirror, occlusion]);

  const onModelLoaded = useCallback((info) => {
    setModelInfo(info);
    setStatus('Model live · anatomical auto-fit active');
  }, []);
  const onModelError = useCallback((modelError) => {
    setError(modelError?.message || 'The model could not be decoded. Check CORS and glTF resources.');
    setStatus('Model decode failed');
  }, []);

  const trackingLabel = freeze ? 'FROZEN' : stats.tracking ? 'LOCKED' : 'SEARCHING';
  const sketchfabReady = capabilities?.sketchfab_configured;
  const anchorLabel = fitMode === 'manual'
    ? `${side} ${target}`
    : `${stats.side || side} ${fitProfile.kind}`;

  return (
    <section className="ar-studio">
      <header className="ar-header">
        <div>
          <span className="ar-kicker">VESPER SPATIAL ENGINE</span>
          <h1>AR FORGE <i>β</i></h1>
        </div>
        <div className="ar-engine-state">
          <span className={engine.ready ? 'is-live' : ''} />
          <b>{engine.ready ? `${engine.delegate} VISION` : 'LOADING VISION'}</b>
          <small>{status}</small>
        </div>
      </header>

      <div className="ar-layout">
        <div className="ar-camera-shell">
          <div
            className="ar-stage"
            ref={stageRef}
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            onPointerCancel={onPointerUp}
            onDoubleClick={resetAlignment}
            onWheel={(event) => {
              if (!asset) return;
              event.preventDefault();
              setAdjustments((current) => ({
                ...current,
                scale: clamp(current.scale * (event.deltaY > 0 ? 0.94 : 1.06), 0.1, 4),
              }));
            }}
          >
            <video
              ref={videoRef}
              className={mirror ? 'is-mirrored' : ''}
              playsInline
              muted
            />
            <ARScene
              asset={asset}
              transformRef={transformRef}
              adjustments={adjustments}
              occlusion={occlusion}
              mirror={mirror}
              fitProfile={fitProfile}
              onLoaded={onModelLoaded}
              onError={onModelError}
            />
            <canvas ref={matteRef} className={`ar-matte ${mirror ? 'is-mirrored' : ''}`} />

            {!cameraActive && (
              <button className="ar-camera-start" onClick={() => startCamera()}>
                <span>◉</span>
                Start device camera
                <small>Camera frames stay on this device</small>
              </button>
            )}
            {cameraActive && !asset && (
              <div className="ar-empty-model">
                <span>◇</span>
                Import a wearable to activate anatomical auto-fit
              </div>
            )}

            <div className="ar-hud ar-hud--left">
              <span>TRACK <b className={stats.tracking ? 'locked' : ''}>{trackingLabel}</b></span>
              <span>ANCHOR <b>{anchorLabel.toUpperCase()}</b></span>
            </div>
            <div className="ar-hud ar-hud--right">
              <span>{stats.fps.toFixed(0)} FPS</span>
              <span>{stats.inference.toFixed(0)} MS</span>
              <span>{Math.round(stats.confidence * 100)}% CONF</span>
            </div>
            {stats.tracking && <div className="ar-lock-reticle"><i /><i /><i /><i /></div>}
          </div>

          <div className="ar-toolbar">
            <button className={freeze ? 'active' : ''} onClick={() => setFreeze((value) => !value)}>
              {freeze ? 'Resume pose' : 'Freeze pose'}
            </button>
            <button className={occlusion ? 'active' : ''} onClick={() => setOcclusion((value) => !value)}>
              Occlusion
            </button>
            <button className={mirror ? 'active' : ''} onClick={() => setMirror((value) => !value)}>
              Mirror
            </button>
            <button onClick={async () => {
              const next = cameraFacing === 'user' ? 'environment' : 'user';
              setCameraFacing(next);
              await startCamera(next);
            }}>Flip camera</button>
            <button onClick={capture}>Capture</button>
            <button onClick={resetAlignment}>Reset fit</button>
          </div>
        </div>

        <aside className="ar-panel">
          <section className="ar-panel-section">
            <div className="ar-section-title"><span>01</span><h2>Model source</h2></div>
            <div className="ar-source">
              <input
                value={source}
                onChange={(event) => setSource(event.target.value)}
                onKeyDown={(event) => event.key === 'Enter' && importModel()}
                placeholder="Sketchfab URL / model ID / HTTPS .glb"
              />
              <button disabled={!source.trim() || importing} onClick={importModel}>
                {importing ? `${Math.round(progress * 100)}%` : 'Import'}
              </button>
            </div>
            <input
              ref={uploadRef}
              hidden
              multiple
              type="file"
              accept=".glb,.gltf,.bin,.png,.jpg,.jpeg,.webp,.ktx2"
              onChange={(event) => importFiles(event.target.files)}
            />
            <button className="ar-upload" onClick={() => uploadRef.current?.click()}>
              Upload GLB / glTF package
            </button>
            <div className="ar-source-meta">
              <span className={sketchfabReady ? 'ok' : ''}>
                Sketchfab {sketchfabReady ? 'authenticated' : 'token required'}
              </span>
              <span>Draco · Meshopt · KTX2</span>
            </div>
            {asset && (
              <div className="ar-model-card">
                <div><span>3D</span><b>{asset.meta?.name || 'Imported model'}</b></div>
                <small>{asset.meta?.author || asset.meta?.source || 'Local asset'}</small>
                {asset.meta?.license && <em>{asset.meta.license}</em>}
                <strong className="ar-fit-badge">
                  {fitProfile.automatic ? 'AUTO' : 'FORCED'} · {fitProfile.label}
                  {' · '}{Math.round(fitProfile.confidence * 100)}%
                </strong>
                {modelInfo && (
                  <small>
                    {modelInfo.meshCount} meshes · {modelInfo.primaryAxis.toUpperCase()}-axis calibrated
                    {modelInfo.skinnedMeshes ? ` · ${modelInfo.boneCount} bones` : ' · rigid wearable'}
                  </small>
                )}
              </div>
            )}
          </section>

          <section className="ar-panel-section">
            <div className="ar-section-title"><span>02</span><h2>Smart wearable fit</h2></div>
            <div className="ar-fit-grid">
              {FIT_MODES.map(([value, label]) => (
                <button
                  key={value}
                  className={fitMode === value ? 'active' : ''}
                  onClick={() => setFitMode(value)}
                >{label}</button>
              ))}
            </div>
            <div className="ar-fit-readout">
              <span>{fitProfile.reason}</span>
              <b>{fitProfile.kind === 'suit' && modelInfo && !modelInfo.retargetable
                ? 'Rigid body fit · rigged GLB recommended'
                : `${fitProfile.label} · anatomical axis lock`}</b>
            </div>
            <small className="ar-manual-label">Manual anchor override</small>
            <div className="ar-target-grid">
              {TARGETS.map(([value, label]) => (
                <button
                  key={value}
                  className={fitMode === 'manual' && target === value ? 'active' : ''}
                  onClick={() => {
                    setFitMode('manual');
                    setTarget(value);
                  }}
                >{label}</button>
              ))}
            </div>
            {(fitProfile.needsSide || (fitMode === 'manual' && ['wrist', 'hand', 'arm'].includes(target))) && (
              <div className="ar-side-toggle">
                <button className={side === 'auto' ? 'active' : ''} onClick={() => setSide('auto')}>Auto</button>
                <button className={side === 'left' ? 'active' : ''} onClick={() => setSide('left')}>Left</button>
                <button className={side === 'right' ? 'active' : ''} onClick={() => setSide('right')}>Right</button>
              </div>
            )}
          </section>

          <section className="ar-panel-section ar-fine-tune">
            <div className="ar-section-title"><span>03</span><h2>Spatial calibration</h2></div>
            <RangeControl label="Scale" value={adjustments.scale} min={0.1} max={4} step={0.01} onChange={(value) => updateAdjustment('scale', value)} />
            <div className="ar-range-pair">
              <RangeControl label="X" value={adjustments.x} min={-1} max={1} step={0.01} onChange={(value) => updateAdjustment('x', value)} />
              <RangeControl label="Y" value={adjustments.y} min={-1} max={1} step={0.01} onChange={(value) => updateAdjustment('y', value)} />
            </div>
            <RangeControl label="Depth" value={adjustments.z} min={-0.6} max={0.6} step={0.01} onChange={(value) => updateAdjustment('z', value)} />
            <div className="ar-range-pair">
              <RangeControl label="Rotate X" value={adjustments.rx} min={-180} max={180} step={1} unit="°" onChange={(value) => updateAdjustment('rx', value)} />
              <RangeControl label="Rotate Y" value={adjustments.ry} min={-180} max={180} step={1} unit="°" onChange={(value) => updateAdjustment('ry', value)} />
            </div>
            <RangeControl label="Rotate Z" value={adjustments.rz} min={-180} max={180} step={1} unit="°" onChange={(value) => updateAdjustment('rz', value)} />
            <p>Drag the model to offset · pinch or mouse-wheel to resize · double-click to recalibrate.</p>
          </section>

          {error && <div className="ar-error">{error}</div>}
        </aside>
      </div>
    </section>
  );
}
