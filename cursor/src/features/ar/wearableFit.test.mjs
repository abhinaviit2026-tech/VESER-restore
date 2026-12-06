import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import {
  AnchorStabilizer,
  AutoSideOwnership,
  landmarkPoint,
  solveAnchor,
} from './arMath.js';
import {
  applyWearableFit,
  classifyWearable,
  correctedNormalizedDimensions,
  getAxisCorrection,
  resolveWearableProfile,
} from './wearableFit.js';

const point = (x, y, z = 0, visibility = 1) => ({
  x, y, z, visibility, presence: visibility,
});

function poseFixture() {
  const pose = Array.from({ length: 33 }, () => point(0.5, 0.5));
  pose[0] = point(0.5, 0.12);
  pose[7] = point(0.46, 0.16);
  pose[8] = point(0.54, 0.16);
  pose[11] = point(0.38, 0.28);
  pose[12] = point(0.62, 0.28);
  pose[13] = point(0.32, 0.46);
  pose[14] = point(0.68, 0.46);
  pose[15] = point(0.28, 0.66);
  pose[16] = point(0.72, 0.66);
  pose[23] = point(0.43, 0.56);
  pose[24] = point(0.57, 0.56);
  pose[25] = point(0.43, 0.76);
  pose[26] = point(0.57, 0.76);
  pose[27] = point(0.43, 0.96);
  pose[28] = point(0.57, 0.96);
  return pose;
}

function rightHandFixture() {
  const hand = Array.from({ length: 21 }, () => point(0.72, 0.66));
  hand[0] = point(0.72, 0.66);
  hand[5] = point(0.69, 0.72);
  hand[9] = point(0.72, 0.78);
  hand[13] = point(0.75, 0.73);
  hand[17] = point(0.78, 0.7);
  return hand;
}

test('semantic classifier recognizes gauntlet, helmet, and rigged suit', () => {
  assert.equal(classifyWearable({ name: 'Energy Gauntlet - Low Poly' }).kind, 'gauntlet');
  assert.equal(classifyWearable({ name: 'Mk 7 Combat Helmet' }).kind, 'helmet');
  assert.equal(
    classifyWearable({ name: 'Unknown armor' }, { skinnedMeshes: 1, boneCount: 24 }).kind,
    'suit',
  );
  assert.equal(
    classifyWearable(
      { name: 'Animated Arc Gauntlet' },
      { skinnedMeshes: 1, boneCount: 18 },
    ).kind,
    'gauntlet',
  );
  assert.equal(
    classifyWearable(
      { name: 'Rigged Combat Helmet' },
      { skinnedMeshes: 1, boneCount: 18 },
    ).kind,
    'helmet',
  );
  assert.equal(classifyWearable({ name: 'Wooden display cube' }).kind, 'prop');
});

test('cover projection keeps MediaPipe X and Z in the same metric', () => {
  const projection = {
    stageWidth: 1600,
    stageHeight: 900,
    videoWidth: 640,
    videoHeight: 480,
  };
  const origin = landmarkPoint(point(0.4, 0.5, 0), projection, false);
  const across = landmarkPoint(point(0.5, 0.5, 0), projection, false);
  const towardCamera = landmarkPoint(point(0.4, 0.5, -0.1), projection, false);
  assert.ok(Math.abs((across.x - origin.x) - (towardCamera.z - origin.z)) < 1e-9);
});

test('gauntlet primary model axis is canonicalized to anatomical Y', () => {
  const profile = resolveWearableProfile('gauntlet');
  const correction = getAxisCorrection(profile, {
    dimensions: [2.385, 0.897, 0.903],
    primaryAxis: 'x',
    primaryDirection: 1,
  });
  const corrected = new THREE.Vector3(1, 0, 0).applyQuaternion(correction);
  assert.ok(corrected.distanceTo(new THREE.Vector3(0, 1, 0)) < 1e-6);
});

test('rigged suit keeps glTF Y-up when a T-pose arm span is the longest axis', () => {
  const profile = resolveWearableProfile('suit');
  const correction = getAxisCorrection(profile, {
    dimensions: [3.2, 2.1, 0.7],
    primaryAxis: 'x',
    primaryDirection: 1,
    skinnedMeshes: 1,
    boneCount: 24,
  });
  const correctedUp = new THREE.Vector3(0, 1, 0).applyQuaternion(correction);
  assert.ok(correctedUp.distanceTo(new THREE.Vector3(0, 1, 0)) < 1e-6);
});

test('axis-corrected gauntlet depth follows its anatomical frame', () => {
  const profile = resolveWearableProfile('gauntlet');
  const dimensions = correctedNormalizedDimensions(profile, {
    dimensions: [0.8, 0.55, 3.1],
    primaryAxis: 'z',
    primaryDirection: 1,
  });
  assert.ok(dimensions.z < 0.3);
  assert.ok(dimensions.y > 0.99);
});

test('real gauntlet proportions scale from forearm length without manual 3.4x compensation', () => {
  const profile = resolveWearableProfile('auto', { name: 'Energy Gauntlet - Low Poly' });
  const fitted = applyWearableFit({
    metric: 0.1,
    measurements: { forearmLength: 0.34, handLength: 0.13 },
  }, profile, {
    dimensions: [2.385, 0.897, 0.903],
    primaryAxis: 'x',
    primaryDirection: 1,
  });
  assert.equal(profile.kind, 'gauntlet');
  assert.ok(fitted.scaleVector.y > 0.3);
  assert.ok(Math.abs(fitted.scaleVector.x - fitted.scaleVector.y) < 1e-9);
});

test('gauntlet solver spatially pairs pose wrist and hand despite mirrored labels', () => {
  const leftHand = rightHandFixture().map((landmark) => ({
    ...landmark,
    x: 1 - landmark.x,
  }));
  const result = {
    poseLandmarks: [poseFixture()],
    // Simulate selfie handedness labels being opposite to the unmirrored frame.
    handLandmarks: [leftHand, rightHandFixture()],
    handWorldLandmarks: [[], []],
    handedness: [
      [{ categoryName: 'Right', score: 0.95 }],
      [{ categoryName: 'Left', score: 0.98 }],
    ],
  };
  const anchor = solveAnchor(result, 'gauntlet', 'auto', 1, false);
  assert.equal(anchor.selectedSide, 'right');
  assert.ok(anchor.confidence > 0.8);
  assert.ok(anchor.measurements.forearmLength > 0.3);

  const elbow = landmarkPoint(result.poseLandmarks[0][14], 1, false);
  const handEnd = landmarkPoint(result.handLandmarks[1][9], 1, false);
  const expected = handEnd.sub(elbow).normalize();
  const actual = new THREE.Vector3(0, 1, 0).applyQuaternion(anchor.quaternion).normalize();
  assert.ok(actual.dot(expected) > 0.995);
});

test('auto gauntlet follows the only detected left hand instead of a visibility tie', () => {
  const leftHand = rightHandFixture().map((landmark) => ({
    ...landmark,
    x: 1 - landmark.x,
  }));
  const anchor = solveAnchor({
    poseLandmarks: [poseFixture()],
    handLandmarks: [leftHand],
    handWorldLandmarks: [[]],
    handedness: [[{ categoryName: 'Right', score: 0.97 }]],
  }, 'gauntlet', 'auto', 1, false);
  assert.equal(anchor.selectedSide, 'left');
  assert.equal(anchor.measurements.handMatched, true);
});

test('gauntlet rejects an implausibly distant hand instead of mixing limbs', () => {
  const farHand = rightHandFixture().map((landmark) => ({
    ...landmark,
    x: landmark.x - 0.22,
    y: landmark.y - 0.58,
  }));
  const anchor = solveAnchor({
    poseLandmarks: [poseFixture()],
    handLandmarks: [farHand],
    handWorldLandmarks: [[]],
    handedness: [[{ categoryName: 'Left', score: 0.99 }]],
  }, 'gauntlet', 'auto', 1, false);
  assert.equal(anchor.measurements.handMatched, false);
  assert.ok(anchor.measurements.handMatchDistance > 0.3);
});

test('auto side ownership is sticky until the tracked hand is genuinely lost', () => {
  const ownership = new AutoSideOwnership(3);
  ownership.observe({
    selectedSide: 'left',
    measurements: { handMatched: true },
  });
  assert.equal(ownership.requested('auto'), 'left');
  ownership.observe({ selectedSide: 'left', measurements: { handMatched: false } });
  ownership.observe({ selectedSide: 'left', measurements: { handMatched: false } });
  assert.equal(ownership.requested('auto'), 'left');
  ownership.observe({ selectedSide: 'left', measurements: { handMatched: false } });
  assert.equal(ownership.requested('auto'), 'auto');
  ownership.observe({
    selectedSide: 'right',
    measurements: { handMatched: true },
  });
  assert.equal(ownership.requested('auto'), 'right');
});

test('helmet solver uses dense face landmarks when available', () => {
  const face = Array.from({ length: 478 }, () => point(0.5, 0.4));
  face[1] = point(0.5, 0.4, -0.04);
  face[10] = point(0.5, 0.2);
  face[152] = point(0.5, 0.62);
  face[234] = point(0.34, 0.4);
  face[454] = point(0.66, 0.4);
  const anchor = solveAnchor({ faceLandmarks: [face] }, 'helmet', 'auto', 1, false);
  assert.ok(anchor.confidence > 0.9);
  assert.ok(anchor.measurements.headWidth > 0.6);
  assert.ok(anchor.measurements.headHeight > 0.8);
});

test('stabilizer preserves fitted non-uniform suit scale', () => {
  const stabilizer = new AnchorStabilizer();
  const output = stabilizer.update({
    position: new THREE.Vector3(0, 0, 0),
    quaternion: new THREE.Quaternion(),
    metric: 1,
    scaleVector: new THREE.Vector3(0.7, 1.8, 0.9),
    confidence: 0.9,
  }, 1000, 12);
  assert.equal(output.valid, true);
  assert.deepEqual(output.scaleVector.toArray(), [0.7, 1.8, 0.9]);
});

test('stabilizer reset makes a distant reacquisition immediate', () => {
  const stabilizer = new AnchorStabilizer();
  const anchor = (x) => ({
    position: new THREE.Vector3(x, 0, 0),
    quaternion: new THREE.Quaternion(),
    metric: 1,
    confidence: 0.9,
  });
  stabilizer.update(anchor(-1), 1000, 12);
  stabilizer.reset();
  const reacquired = stabilizer.update(anchor(1), 2000, 12);
  assert.equal(reacquired.position.x, 1);
});

test('T-pose suit width fits anatomical arm span rather than shoulder width', () => {
  const fitted = applyWearableFit({
    metric: 2,
    measurements: {
      bodyHeight: 2,
      shoulderWidth: 0.5,
      armSpan: 2.05,
    },
  }, resolveWearableProfile('suit'), {
    dimensions: [3.2, 2.1, 0.7],
    primaryAxis: 'x',
    skinnedMeshes: 1,
    boneCount: 24,
  });
  const normalizedWidth = 1;
  assert.ok(fitted.scaleVector.x * normalizedWidth > 1.9);
});
