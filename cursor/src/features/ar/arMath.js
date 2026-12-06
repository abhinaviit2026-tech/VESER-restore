import * as THREE from 'three';

const BODY = {
  nose: 0,
  leftEar: 7,
  rightEar: 8,
  leftShoulder: 11,
  rightShoulder: 12,
  leftElbow: 13,
  rightElbow: 14,
  leftWrist: 15,
  rightWrist: 16,
  leftHip: 23,
  rightHip: 24,
  leftKnee: 25,
  rightKnee: 26,
  leftAnkle: 27,
  rightAnkle: 28,
};

const midpoint = (a, b) => a.clone().add(b).multiplyScalar(0.5);
const average = (points) => points.reduce((sum, point) => sum.add(point), new THREE.Vector3()).multiplyScalar(1 / points.length);
const distance = (a, b) => a.distanceTo(b);
const isLandmark = (point) => point
  && Number.isFinite(point.x)
  && Number.isFinite(point.y)
  && Number.isFinite(point.z ?? 0);

export function landmarkPoint(point, projection, mirror = true) {
  if (!point) return new THREE.Vector3();
  const x = mirror ? 1 - point.x : point.x;
  if (projection && typeof projection === 'object') {
    const stageWidth = Math.max(1, projection.stageWidth || 1);
    const stageHeight = Math.max(1, projection.stageHeight || 1);
    const videoWidth = Math.max(1, projection.videoWidth || stageWidth);
    const videoHeight = Math.max(1, projection.videoHeight || stageHeight);
    const coverScale = Math.max(stageWidth / videoWidth, stageHeight / videoHeight);
    const renderedWidth = videoWidth * coverScale;
    const renderedHeight = videoHeight * coverScale;
    const cropX = (renderedWidth - stageWidth) / 2;
    const cropY = (renderedHeight - stageHeight) / 2;
    const pixelX = x * renderedWidth - cropX;
    const pixelY = point.y * renderedHeight - cropY;
    const normalizedDepthScale = renderedWidth / stageHeight;
    return new THREE.Vector3(
      (pixelX * 2 - stageWidth) / stageHeight,
      1 - pixelY * 2 / stageHeight,
      -(point.z || 0) * 2 * normalizedDepthScale,
    );
  }
  const aspect = Number(projection) || 1;
  return new THREE.Vector3(
    (x * 2 - 1) * aspect,
    1 - point.y * 2,
    -(point.z || 0) * 2 * aspect,
  );
}

function confidence(points) {
  if (!points.length) return 0;
  if (points.some((point) => !isLandmark(point))) return 0;
  return points.reduce((sum, point) =>
    sum + Math.min(point?.visibility ?? 1, point?.presence ?? 1), 0) / points.length;
}

function orientation(xDirection, yDirection) {
  const x = xDirection.clone().normalize();
  let y = yDirection.clone().normalize();
  let z = new THREE.Vector3().crossVectors(x, y);
  if (z.lengthSq() < 0.00001) z.set(0, 0, 1);
  z.normalize();
  y = new THREE.Vector3().crossVectors(z, x).normalize();
  return new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().makeBasis(x, y, z));
}

function selectHand(result, side) {
  const handedness = result.handedness || result.handednesses || [];
  const wanted = side?.toLowerCase();
  let index = wanted === 'auto'
    ? handedness.reduce((best, set, candidate) => (
      (set?.[0]?.score || 0) > (handedness[best]?.[0]?.score || -1) ? candidate : best
    ), 0)
    : handedness.findIndex((set) =>
      (set?.[0]?.categoryName || '').toLowerCase() === wanted);
  if (index < 0 || !result.handLandmarks?.[index]?.length) return null;
  return {
    landmarks: result.handLandmarks[index],
    worldLandmarks: result.handWorldLandmarks?.[index] || [],
    score: handedness[index]?.[0]?.score || 0.75,
    side: (handedness[index]?.[0]?.categoryName || side || 'auto').toLowerCase(),
  };
}

function selectHandNearPoint(result, targetPoint, projection, mirror) {
  const handedness = result.handedness || result.handednesses || [];
  let best = null;
  (result.handLandmarks || []).forEach((landmarks, index) => {
    if (!landmarks?.length || !isLandmark(landmarks[0])) return;
    const wrist = landmarkPoint(landmarks[0], projection, mirror);
    const score = Math.hypot(wrist.x - targetPoint.x, wrist.y - targetPoint.y);
    if (best && score >= best.distance) return;
    best = {
      landmarks,
      worldLandmarks: result.handWorldLandmarks?.[index] || [],
      score: handedness[index]?.[0]?.score || 0.75,
      side: (handedness[index]?.[0]?.categoryName || 'auto').toLowerCase(),
      distance: score,
    };
  });
  return best;
}

function associateHandToPose(result, pose, requestedSide, projection, mirror) {
  const requested = requestedSide === 'left' || requestedSide === 'right'
    ? requestedSide
    : null;
  const candidates = (requested ? [requested] : ['left', 'right']).flatMap((side) => {
    const prefix = side === 'left' ? 'left' : 'right';
    const elbowIndex = BODY[`${prefix}Elbow`];
    const wristIndex = BODY[`${prefix}Wrist`];
    if (!isLandmark(pose[elbowIndex]) || !isLandmark(pose[wristIndex])) return [];
    const elbow = landmarkPoint(pose[elbowIndex], projection, mirror);
    const wrist = landmarkPoint(pose[wristIndex], projection, mirror);
    const forearmLength = distance(elbow, wrist);
    const hand = selectHandNearPoint(result, wrist, projection, mirror);
    const maxDistance = THREE.MathUtils.clamp(forearmLength * 0.72, 0.13, 0.34);
    return [{
      side,
      elbow,
      wrist,
      forearmLength,
      hand,
      maxDistance,
      normalizedDistance: hand ? hand.distance / maxDistance : Infinity,
      poseConfidence: confidence([pose[elbowIndex], pose[wristIndex]]),
    }];
  });
  if (!candidates.length) return null;
  if (!requested) {
    candidates.sort((a, b) => {
      const distanceDelta = a.normalizedDistance - b.normalizedDistance;
      if (Math.abs(distanceDelta) > 0.035) return distanceDelta;
      const handScoreDelta = (b.hand?.score || 0) - (a.hand?.score || 0);
      if (Math.abs(handScoreDelta) > 0.015) return handScoreDelta;
      return b.poseConfidence - a.poseConfidence;
    });
  }
  const match = candidates[0];
  return {
    ...match,
    hand: match.hand && match.hand.distance <= match.maxDistance ? match.hand : null,
    rejectedHandDistance: match.hand && match.hand.distance > match.maxDistance
      ? match.hand.distance
      : null,
  };
}

function solveHand(hand, aspect, mirror) {
  const points = hand.landmarks.map((point) => landmarkPoint(point, aspect, mirror));
  const palm = average([points[0], points[5], points[9], points[13], points[17]]);
  const across = points[5].clone().sub(points[17]);
  const forward = points[9].clone().sub(points[0]);
  return {
    position: palm,
    quaternion: orientation(across, forward),
    metric: Math.max(0.04, distance(points[5], points[17])),
    confidence: hand.score,
    rawAnchor: average([hand.landmarks[0], hand.landmarks[9]]),
    measurements: {
      handWidth: distance(points[5], points[17]),
      handLength: distance(points[0], points[9]),
    },
    selectedSide: hand.side,
  };
}

function choosePoseSide(pose, side) {
  if (side === 'left' || side === 'right') return side;
  const left = confidence([pose[BODY.leftShoulder], pose[BODY.leftElbow], pose[BODY.leftWrist]]);
  const right = confidence([pose[BODY.rightShoulder], pose[BODY.rightElbow], pose[BODY.rightWrist]]);
  return right >= left ? 'right' : 'left';
}

function solveGauntlet(result, side, aspect, mirror) {
  const pose = result.poseLandmarks?.[0];
  if (!pose?.length) {
    const hand = selectHand(result, side || 'auto') || selectHand(result, 'auto');
    if (!hand) return null;
    const solved = solveHand(hand, aspect, mirror);
    const points = hand.landmarks.map((point) => landmarkPoint(point, aspect, mirror));
    const handLength = distance(points[0], points[9]);
    return {
      ...solved,
      metric: Math.max(0.12, handLength * 2.15),
      measurements: {
        ...solved.measurements,
        forearmLength: handLength * 1.75,
      },
    };
  }

  const association = associateHandToPose(result, pose, side, aspect, mirror);
  const selectedSide = association?.side || choosePoseSide(pose, side);
  const prefix = selectedSide === 'left' ? 'left' : 'right';
  const elbowIndex = BODY[`${prefix}Elbow`];
  const wristIndex = BODY[`${prefix}Wrist`];
  if (!isLandmark(pose[elbowIndex]) || !isLandmark(pose[wristIndex])) return null;
  const elbow = association?.elbow || landmarkPoint(pose[elbowIndex], aspect, mirror);
  const wrist = association?.wrist || landmarkPoint(pose[wristIndex], aspect, mirror);
  const hand = association?.hand || null;
  const handPoints = hand?.landmarks?.map((point) => landmarkPoint(point, aspect, mirror));
  const forearm = wrist.clone().sub(elbow);
  const forearmLength = forearm.length();
  const handLength = handPoints?.length ? distance(handPoints[0], handPoints[9]) : forearmLength * 0.42;
  const handForward = handPoints?.length
    ? handPoints[9].clone().sub(handPoints[0]).normalize()
    : forearm.clone().normalize();
  const cuff = wrist.clone().addScaledVector(forearm.clone().normalize(), -forearmLength * 0.42);
  const tip = wrist.clone().addScaledVector(handForward, handLength * 0.96);
  const across = handPoints?.length
    ? handPoints[5].clone().sub(handPoints[17])
    : new THREE.Vector3(-forearm.y, forearm.x, 0);
  const longitudinal = tip.clone().sub(cuff);
  const gauntletLength = longitudinal.length();
  return {
    position: midpoint(cuff, tip),
    quaternion: orientation(across, longitudinal),
    metric: gauntletLength,
    confidence: Math.min(
      confidence([pose[elbowIndex], pose[wristIndex]]),
      hand ? Math.max(0.45, hand.score) : 1,
    ),
    rawAnchor: pose[wristIndex],
    measurements: {
      forearmLength,
      handLength,
      gauntletLength,
      handWidth: handPoints?.length ? distance(handPoints[5], handPoints[17]) : forearmLength * 0.36,
      handMatched: Boolean(hand),
      handMatchDistance: hand?.distance ?? association?.rejectedHandDistance ?? null,
    },
    selectedSide,
  };
}

function solveHelmet(result, aspect, mirror) {
  const face = result.faceLandmarks?.[0];
  if (face?.length > 454 && [1, 10, 152, 234, 454].every((index) => isLandmark(face[index]))) {
    const left = landmarkPoint(face[234], aspect, mirror);
    const right = landmarkPoint(face[454], aspect, mirror);
    const top = landmarkPoint(face[10], aspect, mirror);
    const chin = landmarkPoint(face[152], aspect, mirror);
    const nose = landmarkPoint(face[1], aspect, mirror);
    const center = midpoint(top, chin).lerp(nose, 0.12);
    const headWidth = distance(left, right);
    const headHeight = distance(top, chin);
    return {
      position: center,
      quaternion: orientation(right.clone().sub(left), top.clone().sub(chin)),
      metric: Math.max(headWidth, headHeight),
      confidence: 0.92,
      rawAnchor: face[1],
      measurements: { headWidth, headHeight },
      faceMatrix: result.facialTransformationMatrixes?.[0] || null,
    };
  }
  return null;
}

function solveSuit(result, aspect, mirror) {
  const pose = result.poseLandmarks?.[0];
  if (!pose?.length) return null;
  const required = [BODY.leftShoulder, BODY.rightShoulder, BODY.leftHip, BODY.rightHip];
  if (!required.every((index) => isLandmark(pose[index]))) return null;
  const point = (index) => landmarkPoint(pose[index], aspect, mirror);
  const leftShoulder = point(BODY.leftShoulder);
  const rightShoulder = point(BODY.rightShoulder);
  const shoulderMid = midpoint(leftShoulder, rightShoulder);
  const leftHip = point(BODY.leftHip);
  const rightHip = point(BODY.rightHip);
  const hipMid = midpoint(leftHip, rightHip);
  const torsoLength = distance(shoulderMid, hipMid);
  const shoulderWidth = distance(leftShoulder, rightShoulder);
  const armIndices = [
    BODY.leftShoulder,
    BODY.leftElbow,
    BODY.leftWrist,
    BODY.rightShoulder,
    BODY.rightElbow,
    BODY.rightWrist,
  ];
  const hasArms = armIndices.every((index) => isLandmark(pose[index]))
    && confidence(armIndices.map((index) => pose[index])) >= 0.35;
  const armSpan = hasArms
    ? shoulderWidth
      + distance(point(BODY.leftShoulder), point(BODY.leftElbow))
      + distance(point(BODY.leftElbow), point(BODY.leftWrist))
      + distance(point(BODY.rightShoulder), point(BODY.rightElbow))
      + distance(point(BODY.rightElbow), point(BODY.rightWrist))
    : shoulderWidth * 2.45;
  const nose = isLandmark(pose[BODY.nose]) ? point(BODY.nose) : shoulderMid.clone().add(
    shoulderMid.clone().sub(hipMid).multiplyScalar(0.55),
  );
  const headTop = nose.clone().add(nose.clone().sub(shoulderMid).multiplyScalar(0.58));
  const hasAnkles = isLandmark(pose[BODY.leftAnkle])
    && isLandmark(pose[BODY.rightAnkle])
    && confidence([pose[BODY.leftAnkle], pose[BODY.rightAnkle]]) >= 0.35;
  const bottom = hasAnkles
    ? midpoint(point(BODY.leftAnkle), point(BODY.rightAnkle))
    : hipMid.clone().add(hipMid.clone().sub(shoulderMid).multiplyScalar(1.62));
  const bodyHeight = Math.max(torsoLength * 2.4, distance(headTop, bottom));
  return {
    position: midpoint(headTop, bottom),
    quaternion: orientation(rightShoulder.clone().sub(leftShoulder), shoulderMid.clone().sub(hipMid)),
    metric: bodyHeight,
    confidence: confidence(required.map((index) => pose[index])),
    rawAnchor: {
      x: (pose[BODY.leftShoulder].x + pose[BODY.rightShoulder].x) / 2,
      y: (pose[BODY.leftShoulder].y + pose[BODY.rightShoulder].y) / 2,
      z: (pose[BODY.leftShoulder].z + pose[BODY.rightShoulder].z) / 2,
    },
    measurements: {
      bodyHeight,
      shoulderWidth,
      torsoLength,
      armSpan,
    },
  };
}

export function solveAnchor(result, target, side, aspect, mirror = true) {
  const pose = result.poseLandmarks?.[0];
  const hand = selectHand(result, side);
  if (target === 'gauntlet') return solveGauntlet(result, side, aspect, mirror);
  if (target === 'helmet') return solveHelmet(result, aspect, mirror)
    || solveAnchor(result, 'head', side, aspect, mirror);
  if (target === 'suit') return solveSuit(result, aspect, mirror);
  if (!pose?.length && !hand) return null;

  if ((target === 'hand' || target === 'wrist') && hand) {
    const solved = solveHand(hand, aspect, mirror);
    if (target === 'wrist') {
      const points = hand.landmarks.map((point) => landmarkPoint(point, aspect, mirror));
      solved.position.copy(points[0]);
      solved.metric *= 0.72;
      solved.rawAnchor = hand.landmarks[0];
    }
    return solved;
  }
  if (!pose?.length) return null;

  const point = (index) => landmarkPoint(pose[index], aspect, mirror);
  const leftShoulder = point(BODY.leftShoulder);
  const rightShoulder = point(BODY.rightShoulder);
  const shoulderWidth = distance(leftShoulder, rightShoulder);
  const shoulderMid = midpoint(leftShoulder, rightShoulder);
  const leftHip = point(BODY.leftHip);
  const rightHip = point(BODY.rightHip);
  const hipMid = midpoint(leftHip, rightHip);
  const torsoDown = hipMid.clone().sub(shoulderMid);
  const torsoAcross = rightShoulder.clone().sub(leftShoulder);
  const rawMid = (a, b, mix = 0.5) => ({
    x: pose[a].x + (pose[b].x - pose[a].x) * mix,
    y: pose[a].y + (pose[b].y - pose[a].y) * mix,
    z: pose[a].z + (pose[b].z - pose[a].z) * mix,
  });

  if (target === 'chest') {
    const position = shoulderMid.clone().lerp(hipMid, 0.36);
    return {
      position,
      quaternion: orientation(torsoAcross, torsoDown.clone().multiplyScalar(-1)),
      metric: shoulderWidth * 0.78,
      confidence: confidence([
        pose[BODY.leftShoulder], pose[BODY.rightShoulder], pose[BODY.leftHip], pose[BODY.rightHip],
      ]),
      rawAnchor: rawMid(BODY.leftShoulder, BODY.rightHip, 0.43),
      measurements: {
        shoulderWidth,
        torsoLength: distance(shoulderMid, hipMid),
      },
    };
  }

  if (target === 'head') {
    const leftEar = point(BODY.leftEar);
    const rightEar = point(BODY.rightEar);
    const nose = point(BODY.nose);
    const earMid = midpoint(leftEar, rightEar);
    const headUp = earMid.clone().sub(shoulderMid);
    return {
      position: earMid.clone().lerp(nose, 0.2),
      quaternion: orientation(rightEar.clone().sub(leftEar), headUp),
      metric: Math.max(distance(leftEar, rightEar) * 1.25, shoulderWidth * 0.42),
      confidence: confidence([pose[BODY.nose], pose[BODY.leftEar], pose[BODY.rightEar]]),
      rawAnchor: rawMid(BODY.leftEar, BODY.rightEar),
      measurements: {
        headWidth: distance(leftEar, rightEar) * 1.25,
        headHeight: distance(earMid, shoulderMid) * 0.72,
      },
    };
  }

  const selectedSide = choosePoseSide(pose, side);
  const prefix = selectedSide === 'left' ? 'left' : 'right';
  const shoulderIndex = BODY[`${prefix}Shoulder`];
  const elbowIndex = BODY[`${prefix}Elbow`];
  const wristIndex = BODY[`${prefix}Wrist`];
  const shoulder = point(shoulderIndex);
  const elbow = point(elbowIndex);
  const wrist = point(wristIndex);
  const forearm = wrist.clone().sub(elbow);
  const across = new THREE.Vector3(-forearm.y, forearm.x, Math.min(0.3, forearm.z));

  if (target === 'arm') {
    return {
      position: midpoint(elbow, wrist),
      quaternion: orientation(across, forearm),
      metric: Math.max(distance(elbow, wrist) * 0.72, shoulderWidth * 0.16),
      confidence: confidence([pose[shoulderIndex], pose[elbowIndex], pose[wristIndex]]),
      rawAnchor: rawMid(elbowIndex, wristIndex),
      measurements: {
        forearmLength: distance(elbow, wrist),
        shoulderWidth,
      },
      selectedSide,
    };
  }

  return {
    position: wrist,
    quaternion: orientation(across, forearm),
    metric: shoulderWidth * 0.16,
    confidence: confidence([pose[elbowIndex], pose[wristIndex]]),
    rawAnchor: pose[wristIndex],
    measurements: {
      forearmLength: distance(elbow, wrist),
      shoulderWidth,
    },
    selectedSide,
  };
}

class LowPass {
  value = 0;
  ready = false;

  filter(value, alpha) {
    if (!this.ready) {
      this.value = value;
      this.ready = true;
    } else {
      this.value = alpha * value + (1 - alpha) * this.value;
    }
    return this.value;
  }

  reset() { this.ready = false; }
}

class OneEuro {
  constructor(minCutoff = 1.25, beta = 0.035, derivativeCutoff = 1) {
    this.minCutoff = minCutoff;
    this.beta = beta;
    this.derivativeCutoff = derivativeCutoff;
    this.value = new LowPass();
    this.derivative = new LowPass();
    this.previous = null;
  }

  alpha(dt, cutoff) {
    const tau = 1 / (2 * Math.PI * cutoff);
    return 1 / (1 + tau / Math.max(0.001, dt));
  }

  filter(value, dt) {
    const velocity = this.previous == null ? 0 : (value - this.previous) / Math.max(0.001, dt);
    this.previous = value;
    const smoothVelocity = this.derivative.filter(velocity, this.alpha(dt, this.derivativeCutoff));
    const cutoff = this.minCutoff + this.beta * Math.abs(smoothVelocity);
    return this.value.filter(value, this.alpha(dt, cutoff));
  }

  reset() {
    this.value.reset();
    this.derivative.reset();
    this.previous = null;
  }
}

export class AutoSideOwnership {
  constructor(missLimit = 5) {
    this.missLimit = missLimit;
    this.side = null;
    this.misses = 0;
  }

  requested(explicitSide = 'auto') {
    if (explicitSide === 'left' || explicitSide === 'right') return explicitSide;
    return this.side || 'auto';
  }

  observe(anchor, explicitSide = 'auto') {
    if (explicitSide === 'left' || explicitSide === 'right') {
      this.reset();
      return explicitSide;
    }
    if (anchor?.selectedSide && anchor.measurements?.handMatched === true) {
      this.side = anchor.selectedSide;
      this.misses = 0;
    } else if (this.side) {
      this.misses += 1;
      if (this.misses >= this.missLimit) this.reset();
    }
    return this.side;
  }

  reset() {
    this.side = null;
    this.misses = 0;
  }
}

export class AnchorStabilizer {
  constructor() {
    this.positionFilters = [new OneEuro(), new OneEuro(), new OneEuro(1.1, 0.025)];
    this.scaleFilter = new OneEuro(1.1, 0.025);
    this.scaleVectorFilters = [new OneEuro(1.1, 0.025), new OneEuro(1.1, 0.025), new OneEuro(1.1, 0.025)];
    this.position = new THREE.Vector3();
    this.quaternion = new THREE.Quaternion();
    this.scaleVector = new THREE.Vector3();
    this.scale = 0;
    this.lastTimestamp = 0;
    this.valid = false;
    this.lastRawPosition = null;
    this.velocity = new THREE.Vector3();
  }

  reset() {
    this.positionFilters.forEach((filter) => filter.reset());
    this.scaleFilter.reset();
    this.scaleVectorFilters.forEach((filter) => filter.reset());
    this.lastTimestamp = 0;
    this.valid = false;
    this.lastRawPosition = null;
    this.velocity.set(0, 0, 0);
  }

  update(anchor, timestamp, latencyMs = 0) {
    if (!anchor || anchor.confidence < 0.35) return { ...this.snapshot(), valid: false };
    const dt = this.lastTimestamp ? Math.min(0.1, (timestamp - this.lastTimestamp) / 1000) : 1 / 30;
    if (this.lastRawPosition && dt > 0) {
      this.velocity.lerp(anchor.position.clone().sub(this.lastRawPosition).divideScalar(dt), 0.28);
    }
    this.lastRawPosition = anchor.position.clone();
    this.lastTimestamp = timestamp;

    const lead = Math.min(0.045, Math.max(0, latencyMs / 1000) * 0.45);
    const predicted = anchor.position.clone().addScaledVector(this.velocity, lead);
    this.position.set(
      this.positionFilters[0].filter(predicted.x, dt),
      this.positionFilters[1].filter(predicted.y, dt),
      this.positionFilters[2].filter(predicted.z, dt),
    );
    this.scale = this.scaleFilter.filter(anchor.metric, dt);
    const rawScaleVector = anchor.scaleVector || new THREE.Vector3(anchor.metric, anchor.metric, anchor.metric);
    this.scaleVector.set(
      this.scaleVectorFilters[0].filter(rawScaleVector.x, dt),
      this.scaleVectorFilters[1].filter(rawScaleVector.y, dt),
      this.scaleVectorFilters[2].filter(rawScaleVector.z, dt),
    );

    if (!this.valid) this.quaternion.copy(anchor.quaternion);
    else {
      const angle = this.quaternion.angleTo(anchor.quaternion);
      const alpha = THREE.MathUtils.clamp(0.12 + angle * 0.55 + dt * 2.2, 0.12, 0.72);
      this.quaternion.slerp(anchor.quaternion, alpha);
    }
    this.valid = true;
    return this.snapshot(anchor.confidence, anchor.rawAnchor);
  }

  snapshot(confidence = 0, rawAnchor = null) {
    return {
      valid: this.valid,
      position: this.position.clone(),
      quaternion: this.quaternion.clone(),
      scale: this.scale,
      scaleVector: this.scaleVector.clone(),
      confidence,
      rawAnchor,
      velocity: this.velocity.clone(),
    };
  }
}

export const OCCLUSION_SEGMENTS = [
  [11, 13], [13, 15], [12, 14], [14, 16],
  [11, 12], [11, 23], [12, 24], [23, 24],
  [23, 25], [25, 27], [24, 26], [26, 28],
];
