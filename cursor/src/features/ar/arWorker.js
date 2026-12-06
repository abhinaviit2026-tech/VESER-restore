import {
  FaceLandmarker,
  FilesetResolver,
  HandLandmarker,
  PoseLandmarker,
} from '@mediapipe/tasks-vision';

const VERSION = '0.10.35';
const WASM_ROOT = `https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@${VERSION}/wasm`;
const POSE_MODEL =
  'https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task';
const HAND_MODEL =
  'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task';
const FACE_MODEL =
  'https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task';

let poseLandmarker;
let handLandmarker;
let faceLandmarker;
let faceInitializing;
let delegate = 'GPU';
let target = 'wrist';
let frameNumber = 0;
let lastPose = { landmarks: [], worldLandmarks: [] };
let lastFace = { landmarks: [], matrices: [] };

const copyLandmarks = (sets = []) =>
  sets.map((landmarks) => landmarks.map((point) => ({
    x: point.x,
    y: point.y,
    z: point.z,
    visibility: point.visibility ?? 1,
    presence: point.presence ?? 1,
  })));

const copyCategories = (sets = []) =>
  sets.map((categories) => categories.map((item) => ({
    categoryName: item.categoryName,
    displayName: item.displayName,
    score: item.score,
  })));

const copyMatrices = (matrices = []) => matrices.map((matrix) => ({
  rows: matrix.rows,
  columns: matrix.columns,
  data: [...matrix.data],
}));

async function prepareWorkerFileset() {
  const fileset = await FilesetResolver.forVisionTasks(WASM_ROOT);
  // MediaPipe ships its WASM bootstrap as a classic script. A module worker
  // cannot importScripts() it, and dynamic import keeps ModuleFactory scoped
  // inside that module. Evaluate the official loader once as a classic worker
  // script so Tasks Vision can consume its global factory off the UI thread.
  if (!self.ModuleFactory && fileset.wasmLoaderPath) {
    const response = await fetch(fileset.wasmLoaderPath);
    if (!response.ok) throw new Error(`Vision WASM loader returned HTTP ${response.status}`);
    const source = await response.text();
    (0, eval)(`${source}\n//# sourceURL=${fileset.wasmLoaderPath}`);
  }
  if (!self.ModuleFactory) throw new Error('Vision WASM factory did not initialize.');
  return { ...fileset, wasmLoaderPath: undefined };
}

async function createTasks(nextDelegate) {
  const common = {
    runningMode: 'VIDEO',
    baseOptions: { delegate: nextDelegate },
  };
  const pose = await PoseLandmarker.createFromOptions(await prepareWorkerFileset(), {
    ...common,
    baseOptions: { ...common.baseOptions, modelAssetPath: POSE_MODEL },
    numPoses: 1,
    minPoseDetectionConfidence: 0.55,
    minPosePresenceConfidence: 0.55,
    minTrackingConfidence: 0.58,
    outputSegmentationMasks: true,
  });
  const hand = await HandLandmarker.createFromOptions(await prepareWorkerFileset(), {
    ...common,
    baseOptions: { ...common.baseOptions, modelAssetPath: HAND_MODEL },
    numHands: 2,
    minHandDetectionConfidence: 0.5,
    minHandPresenceConfidence: 0.5,
    minTrackingConfidence: 0.56,
  });
  return { pose, hand };
}

async function ensureFaceLandmarker() {
  if (faceLandmarker) return faceLandmarker;
  if (!faceInitializing) {
    faceInitializing = (async () => {
      const fileset = await prepareWorkerFileset();
      const face = await FaceLandmarker.createFromOptions(fileset, {
        runningMode: 'VIDEO',
        baseOptions: { delegate, modelAssetPath: FACE_MODEL },
        numFaces: 1,
        minFaceDetectionConfidence: 0.55,
        minFacePresenceConfidence: 0.55,
        minTrackingConfidence: 0.58,
        outputFaceBlendshapes: false,
        outputFacialTransformationMatrixes: true,
      });
      faceLandmarker = face;
      self.postMessage({ type: 'face-ready', delegate });
      return face;
    })().finally(() => {
      faceInitializing = null;
    });
  }
  return faceInitializing;
}

async function init() {
  try {
    ({ pose: poseLandmarker, hand: handLandmarker } = await createTasks('GPU'));
  } catch (gpuError) {
    delegate = 'CPU';
    try {
      poseLandmarker?.close();
      handLandmarker?.close();
      faceLandmarker?.close();
      ({ pose: poseLandmarker, hand: handLandmarker } = await createTasks('CPU'));
    } catch (cpuError) {
      self.postMessage({
        type: 'fatal',
        message: `MediaPipe failed to start: ${cpuError?.message || gpuError?.message || 'unknown error'}`,
      });
      return;
    }
  }
  self.postMessage({ type: 'ready', delegate });
}

function extractMask(result) {
  const mask = result?.segmentationMasks?.[0];
  if (!mask) return null;
  try {
    if (frameNumber % 3 !== 0) return null;
    const values = mask.getAsFloat32Array();
    const rgba = new Uint8ClampedArray(values.length * 4);
    for (let index = 0; index < values.length; index += 1) {
      const alpha = Math.min(1, Math.max(0, (values[index] - 0.38) / 0.34));
      const offset = index * 4;
      rgba[offset] = 255;
      rgba[offset + 1] = 255;
      rgba[offset + 2] = 255;
      rgba[offset + 3] = Math.round(alpha * 255);
    }
    return {
      width: mask.width,
      height: mask.height,
      rgba,
    };
  } catch {
    return null;
  } finally {
    try { mask.close(); } catch { /* MediaPipe build without close(). */ }
  }
}

async function detect(frame, timestamp) {
  const started = performance.now();
  frameNumber += 1;
  const needsDenseHand = ['hand', 'wrist', 'arm', 'gauntlet'].includes(target);
  const needsFace = ['head', 'helmet'].includes(target);
  const runPose = needsDenseHand
    ? frameNumber % 2 === 1 || !lastPose.landmarks.length
    : !needsFace || frameNumber % 2 === 1 || !lastPose.landmarks.length;
  let poseResult;
  let handResult;
  let faceResult;
  let mask = null;

  try {
    if (runPose) {
      poseResult = poseLandmarker.detectForVideo(frame, timestamp);
      lastPose = {
        landmarks: copyLandmarks(poseResult.landmarks),
        worldLandmarks: copyLandmarks(poseResult.worldLandmarks),
      };
      mask = extractMask(poseResult);
    }
    if (needsDenseHand) {
      handResult = handLandmarker.detectForVideo(frame, timestamp);
    }
    if (needsFace && faceLandmarker && (frameNumber % 2 === 1 || !lastFace.landmarks.length)) {
      faceResult = faceLandmarker.detectForVideo(frame, timestamp);
      lastFace = {
        landmarks: copyLandmarks(faceResult.faceLandmarks),
        matrices: copyMatrices(faceResult.facialTransformationMatrixes),
      };
    }
  } finally {
    frame.close();
  }

  const payload = {
    type: 'result',
    timestamp,
    inferenceMs: performance.now() - started,
    delegate,
    poseLandmarks: lastPose.landmarks,
    poseWorldLandmarks: lastPose.worldLandmarks,
    handLandmarks: copyLandmarks(handResult?.landmarks),
    handWorldLandmarks: copyLandmarks(handResult?.worldLandmarks),
    handedness: copyCategories(handResult?.handedness || handResult?.handednesses),
    handednesses: copyCategories(handResult?.handedness || handResult?.handednesses),
    faceLandmarks: lastFace.landmarks,
    facialTransformationMatrixes: lastFace.matrices,
    mask: mask ? { width: mask.width, height: mask.height, rgba: mask.rgba } : null,
  };
  self.postMessage(payload, mask ? [mask.rgba.buffer] : []);
}

self.onmessage = async ({ data }) => {
  if (data.type === 'config') {
    target = data.target || target;
    if (['head', 'helmet'].includes(target)) {
      ensureFaceLandmarker().catch((error) => {
        self.postMessage({
          type: 'frame-error',
          message: `Face tracking could not start: ${error?.message || String(error)}`,
        });
      });
    }
    return;
  }
  if (data.type === 'frame' && poseLandmarker && handLandmarker) {
    try {
      await detect(data.frame, data.timestamp);
    } catch (error) {
      try { data.frame?.close(); } catch { /* noop */ }
      self.postMessage({ type: 'frame-error', message: error?.message || String(error) });
    }
  }
};

init();
