import test from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { createPoseRetargeter } from './wearableRetarget.js';

const landmark = (x, y, z = 0, confidence = 1) => ({
  x,
  y,
  z,
  visibility: confidence,
  presence: confidence,
});

function arm(root, side) {
  const upper = new THREE.Bone();
  upper.name = `${side}UpperArm`;
  const lower = new THREE.Bone();
  lower.name = `${side}LowerArm`;
  lower.position.set(0, 1, 0);
  const hand = new THREE.Bone();
  hand.name = `${side}Hand`;
  hand.position.set(0, 1, 0);
  lower.add(hand);
  upper.add(lower);
  root.add(upper);
  return { upper, lower };
}

test('rigged suit retargeter drives recognized humanoid arm bones', () => {
  const scene = new THREE.Group();
  const left = arm(scene, 'Left');
  arm(scene, 'Right');
  scene.updateMatrixWorld(true);

  const retargeter = createPoseRetargeter(scene);
  assert.equal(retargeter.supported, true);
  assert.ok(retargeter.drivenBones.includes('leftUpperArm'));
  assert.ok(retargeter.drivenBones.includes('rightLowerArm'));

  const pose = Array.from({ length: 33 }, () => landmark(0.5, 0.5));
  pose[11] = landmark(0.42, 0.38);
  pose[13] = landmark(0.27, 0.38);
  pose[15] = landmark(0.12, 0.38);
  pose[12] = landmark(0.58, 0.38);
  pose[14] = landmark(0.73, 0.38);
  pose[16] = landmark(0.88, 0.38);

  retargeter.update({ poseLandmarks: [pose] }, 1, false, 1);
  const drivenDirection = new THREE.Vector3(0, 1, 0)
    .applyQuaternion(left.upper.quaternion)
    .normalize();
  assert.ok(drivenDirection.dot(new THREE.Vector3(-1, 0, 0)) > 0.99);
  const distalWorldDirection = new THREE.Vector3(0, 1, 0)
    .transformDirection(left.lower.matrixWorld);
  assert.ok(distalWorldDirection.dot(new THREE.Vector3(-1, 0, 0)) > 0.99);
});

test('retargeter ignores low-confidence hidden limbs', () => {
  const scene = new THREE.Group();
  const left = arm(scene, 'Left');
  arm(scene, 'Right');
  const retargeter = createPoseRetargeter(scene);
  const pose = Array.from({ length: 33 }, () => landmark(0.5, 0.5));
  pose[11] = landmark(0.42, 0.38);
  pose[13] = landmark(0.12, 0.7, 0, 0.1);
  const before = left.upper.quaternion.clone();
  retargeter.update({ poseLandmarks: [pose] }, 1, false, 1);
  assert.ok(left.upper.quaternion.angleTo(before) < 1e-9);
});

test('retargeter compensates for non-uniform parent scale', () => {
  const scene = new THREE.Group();
  scene.scale.set(0.5, 2, 1);
  const left = arm(scene, 'Left');
  arm(scene, 'Right');
  scene.updateMatrixWorld(true);
  const retargeter = createPoseRetargeter(scene);
  const pose = Array.from({ length: 33 }, () => landmark(0.5, 0.5));
  pose[11] = landmark(0.46, 0.54);
  pose[13] = landmark(0.26, 0.38);
  pose[15] = landmark(0.12, 0.3);
  pose[12] = landmark(0.54, 0.54);
  pose[14] = landmark(0.74, 0.38);
  pose[16] = landmark(0.88, 0.3);

  retargeter.update({ poseLandmarks: [pose] }, 1, false, 1);
  scene.updateMatrixWorld(true);
  const worldDirection = new THREE.Vector3(0, 1, 0)
    .transformDirection(left.upper.matrixWorld);
  const expected = new THREE.Vector3(
    (pose[13].x - pose[11].x) * 2,
    (pose[11].y - pose[13].y) * 2,
    0,
  ).normalize();
  assert.ok(worldDirection.dot(expected) > 0.99);
});
