import * as THREE from 'three';

const AXES = {
  x: new THREE.Vector3(1, 0, 0),
  y: new THREE.Vector3(0, 1, 0),
  z: new THREE.Vector3(0, 0, 1),
};

const KEYWORDS = {
  gauntlet: [
    /\bgauntlet\b/i, /\bglove\b/i, /\bbracer\b/i, /\bvambrace\b/i,
    /\bwrist(?:band|guard)?\b/i, /\bforearm\b/i, /\bhand armor\b/i,
  ],
  helmet: [
    /\bhelmet\b/i, /\bheadgear\b/i, /\bvisor\b/i, /\bmask\b/i,
    /\bcrown\b/i, /\bhead armor\b/i, /\bhood\b/i,
  ],
  suit: [
    /\b(?:power |space |iron man |mech |exo)?suit\b/i, /\bbody ?armor\b/i,
    /\barmou?r set\b/i, /\bchestplate\b/i, /\bexoskeleton\b/i,
    /\bbodysuit\b/i, /\bcostume\b/i, /\bfull ?body\b/i,
  ],
};

export const WEARABLE_PROFILES = Object.freeze({
  prop: Object.freeze({
    kind: 'prop',
    label: 'Generic prop',
    target: 'wrist',
    needsSide: true,
    axisMode: 'none',
    revealRadius: 0.11,
  }),
  gauntlet: Object.freeze({
    kind: 'gauntlet',
    label: 'Forearm gauntlet',
    target: 'gauntlet',
    needsSide: true,
    axisMode: 'primary-to-y',
    revealRadius: 0.18,
  }),
  helmet: Object.freeze({
    kind: 'helmet',
    label: 'Head helmet',
    target: 'helmet',
    needsSide: false,
    axisMode: 'y-up',
    revealRadius: 0.23,
  }),
  suit: Object.freeze({
    kind: 'suit',
    label: 'Full-body suit',
    target: 'suit',
    needsSide: false,
    // glTF humanoids are conventionally authored Y-up. In a T/A-pose the arm
    // span can be the largest bounding-box dimension, so treating the longest
    // axis as body height would rotate a correctly rigged suit onto its side.
    axisMode: 'y-up',
    revealRadius: 0.4,
  }),
});

const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

function sourceText(meta = {}) {
  return [
    meta.name,
    meta.title,
    meta.source,
    meta.viewer_url,
    ...(Array.isArray(meta.tags) ? meta.tags : []),
  ].filter(Boolean).join(' ');
}

export function classifyWearable(meta = {}, geometry = null) {
  const text = sourceText(meta);
  const scores = { gauntlet: 0, helmet: 0, suit: 0 };
  for (const [kind, patterns] of Object.entries(KEYWORDS)) {
    for (const pattern of patterns) {
      if (pattern.test(text)) scores[kind] += pattern.source.length > 18 ? 2 : 1;
    }
  }

  if ((geometry?.skinnedMeshes || 0) > 0 && (geometry?.boneCount || 0) >= 8) {
    const strongestPart = scores.gauntlet >= scores.helmet ? 'gauntlet' : 'helmet';
    const hasExplicitPart = scores[strongestPart] > 0;
    // A rig is strong evidence for a full suit only when metadata did not
    // explicitly identify a smaller wearable. Rigged gloves and helmets are
    // valid assets and must keep their anatomical hand/head targets.
    if (scores.suit > 0 || !hasExplicitPart) scores.suit += 4;
    else scores[strongestPart] += 2;
  }
  if (/\barmor\b|\barmour\b|\bwearable\b/i.test(text)) {
    if (scores.gauntlet) scores.gauntlet += 1;
    if (scores.helmet) scores.helmet += 1;
    if (scores.suit) scores.suit += 1;
  }

  const ranked = Object.entries(scores).sort((a, b) => b[1] - a[1]);
  if (!ranked[0][1]) {
    return { kind: 'prop', confidence: 0.25, reason: 'No wearable semantics detected' };
  }
  const margin = ranked[0][1] - ranked[1][1];
  return {
    kind: ranked[0][0],
    confidence: clamp(0.58 + ranked[0][1] * 0.08 + margin * 0.04, 0, 0.99),
    reason: `${ranked[0][0]} metadata${geometry?.skinnedMeshes ? ' + rig geometry' : ''}`,
  };
}

export function resolveWearableProfile(mode = 'auto', meta = {}, geometry = null) {
  const detected = classifyWearable(meta, geometry);
  const kind = mode === 'auto' ? detected.kind : (WEARABLE_PROFILES[mode] ? mode : 'prop');
  return {
    ...WEARABLE_PROFILES[kind],
    detectedKind: detected.kind,
    confidence: mode === 'auto' ? detected.confidence : 1,
    reason: mode === 'auto' ? detected.reason : 'Manual fit override',
    automatic: mode === 'auto',
  };
}

function dominantAxis(dimensions = [1, 1, 1]) {
  const values = dimensions.map((value) => Math.abs(Number(value) || 0));
  const index = values.indexOf(Math.max(...values));
  return ['x', 'y', 'z'][Math.max(0, index)];
}

export function getAxisCorrection(profile, geometry = null) {
  const correction = new THREE.Quaternion();
  if (!geometry || profile?.axisMode === 'none' || profile?.axisMode === 'y-up') return correction;
  const sourceAxis = geometry.primaryAxis || dominantAxis(geometry.dimensions);
  const direction = geometry.primaryDirection === -1 ? -1 : 1;
  const source = AXES[sourceAxis].clone().multiplyScalar(direction);
  return correction.setFromUnitVectors(source, AXES.y);
}

export function correctedNormalizedDimensions(profile, geometry = null) {
  const dimensions = (geometry?.dimensions || [1, 1, 1])
    .map((value) => Math.max(0.0001, Math.abs(Number(value) || 0)));
  const maxDimension = Math.max(...dimensions);
  const normalized = new THREE.Vector3(...dimensions).divideScalar(maxDimension);
  const rotation = new THREE.Matrix4().makeRotationFromQuaternion(getAxisCorrection(profile, geometry));
  const elements = rotation.elements;
  return new THREE.Vector3(
    Math.abs(elements[0]) * normalized.x + Math.abs(elements[4]) * normalized.y + Math.abs(elements[8]) * normalized.z,
    Math.abs(elements[1]) * normalized.x + Math.abs(elements[5]) * normalized.y + Math.abs(elements[9]) * normalized.z,
    Math.abs(elements[2]) * normalized.x + Math.abs(elements[6]) * normalized.y + Math.abs(elements[10]) * normalized.z,
  );
}

export function applyWearableFit(anchor, profile, geometry = null) {
  if (!anchor) return null;
  const kind = profile?.kind || 'prop';
  const measurements = anchor.measurements || {};
  const model = correctedNormalizedDimensions(profile, geometry);
  let scaleVector;

  if (kind === 'gauntlet') {
    const desiredLength = Math.max(
      0.08,
      measurements.gauntletLength
        || ((measurements.forearmLength || anchor.metric) * 0.55
          + (measurements.handLength || 0) * 1.02),
    );
    const uniform = desiredLength / Math.max(0.08, model.y);
    scaleVector = new THREE.Vector3(uniform, uniform, uniform);
  } else if (kind === 'helmet') {
    const widthFit = (measurements.headWidth || anchor.metric) * 1.34 / Math.max(0.12, model.x);
    const heightFit = (measurements.headHeight || anchor.metric) * 1.2 / Math.max(0.12, model.y);
    const uniform = Math.max(widthFit, heightFit);
    scaleVector = new THREE.Vector3(uniform, uniform, uniform);
  } else if (kind === 'suit') {
    const heightFit = (measurements.bodyHeight || anchor.metric) * 1.04 / Math.max(0.12, model.y);
    const isWideBindPose = model.x / Math.max(0.001, model.y) >= 0.68;
    const desiredWidth = isWideBindPose
      ? (measurements.armSpan || (measurements.shoulderWidth || anchor.metric * 0.34) * 2.45)
      : (measurements.shoulderWidth || anchor.metric * 0.34) * 1.12;
    const widthFit = desiredWidth * (isWideBindPose ? 1.02 : 1) / Math.max(0.12, model.x);
    const xRatio = clamp(widthFit / Math.max(0.001, heightFit), 0.5, 1.42);
    const xScale = heightFit * xRatio;
    const depthScale = THREE.MathUtils.lerp(xScale, heightFit, 0.35);
    scaleVector = new THREE.Vector3(xScale, heightFit, depthScale);
  } else {
    const uniform = Math.max(0.02, anchor.metric);
    scaleVector = new THREE.Vector3(uniform, uniform, uniform);
  }

  scaleVector.set(
    clamp(scaleVector.x, 0.01, 6),
    clamp(scaleVector.y, 0.01, 6),
    clamp(scaleVector.z, 0.01, 6),
  );
  return {
    ...anchor,
    metric: (scaleVector.x + scaleVector.y + scaleVector.z) / 3,
    scaleVector,
    fitKind: kind,
  };
}
