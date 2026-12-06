import * as THREE from 'three';
import { landmarkPoint } from './arMath.js';

const midpoint = (a, b) => a.clone().add(b).multiplyScalar(0.5);
const normalizeName = (name = '') => name.toLowerCase().replace(/[^a-z0-9]/g, '');

const DRIVERS = [
  {
    key: 'leftUpperArm',
    aliases: ['leftupperarm', 'upperarml', 'lupperarm', 'leftarm'],
    start: [11],
    end: [13],
  },
  {
    key: 'leftLowerArm',
    aliases: ['leftlowerarm', 'leftforearm', 'lowerarml', 'forearml'],
    start: [13],
    end: [15],
  },
  {
    key: 'rightUpperArm',
    aliases: ['rightupperarm', 'upperarmr', 'rupperarm', 'rightarm'],
    start: [12],
    end: [14],
  },
  {
    key: 'rightLowerArm',
    aliases: ['rightlowerarm', 'rightforearm', 'lowerarmr', 'forearmr'],
    start: [14],
    end: [16],
  },
  {
    key: 'leftUpperLeg',
    aliases: ['leftupperleg', 'leftthigh', 'upperlegl', 'thighl'],
    start: [23],
    end: [25],
  },
  {
    key: 'leftLowerLeg',
    aliases: ['leftlowerleg', 'leftshin', 'lowerlegl', 'calfl'],
    start: [25],
    end: [27],
  },
  {
    key: 'rightUpperLeg',
    aliases: ['rightupperleg', 'rightthigh', 'upperlegr', 'thighr'],
    start: [24],
    end: [26],
  },
  {
    key: 'rightLowerLeg',
    aliases: ['rightlowerleg', 'rightshin', 'lowerlegr', 'calfr'],
    start: [26],
    end: [28],
  },
  {
    key: 'spine',
    aliases: ['spine2', 'upperchest', 'chest', 'spine1', 'spine'],
    start: [23, 24],
    end: [11, 12],
  },
  {
    key: 'head',
    aliases: ['head', 'headbone'],
    // Shoulder-center to nose is a stable "up" vector for a skeletal head.
    // Ear-to-nose points forward and would pitch a neutral head by ~90 degrees.
    start: [11, 12],
    end: [0],
  },
];

function averageLandmarks(pose, indices, projection, mirror) {
  const points = indices
    .filter((index) => {
      const point = pose[index];
      return point
        && Number.isFinite(point.x)
        && Number.isFinite(point.y)
        && Number.isFinite(point.z ?? 0)
        && Math.min(point.visibility ?? 1, point.presence ?? 1) >= 0.45;
    })
    .map((index) => landmarkPoint(pose[index], projection, mirror));
  if (!points.length) return null;
  if (points.length === 1) return points[0];
  return points.reduce((sum, point) => sum.add(point), new THREE.Vector3()).multiplyScalar(1 / points.length);
}

function findBone(bones, aliases) {
  const exact = bones.find((bone) => aliases.includes(normalizeName(bone.name)));
  if (exact) return exact;
  return bones.find((bone) => aliases.some((alias) => normalizeName(bone.name).includes(alias))) || null;
}

function firstBoneChild(bone) {
  const queue = [...bone.children];
  while (queue.length) {
    const candidate = queue.shift();
    if (candidate.isBone && candidate.position.lengthSq() > 1e-8) return candidate;
    queue.push(...candidate.children);
  }
  return null;
}

function hierarchyDepth(object) {
  let depth = 0;
  let current = object?.parent;
  while (current) {
    depth += 1;
    current = current.parent;
  }
  return depth;
}

export function createPoseRetargeter(scene) {
  const bones = [];
  scene.traverse((object) => {
    if (object.isBone) bones.push(object);
  });

  const mappings = DRIVERS.map((driver) => {
    const bone = findBone(bones, driver.aliases);
    if (!bone) return null;
    const child = firstBoneChild(bone);
    const restDirection = child?.position.clone().normalize() || new THREE.Vector3(0, 1, 0);
    const restQuaternion = bone.quaternion.clone();
    const restDirectionInParent = restDirection.clone().applyQuaternion(restQuaternion).normalize();
    return {
      ...driver,
      bone,
      restQuaternion,
      restDirectionInParent,
    };
  }).filter(Boolean).sort((a, b) => hierarchyDepth(a.bone) - hierarchyDepth(b.bone));

  const parentWorldInverse = new THREE.Matrix4();
  const targetQuaternion = new THREE.Quaternion();
  const deltaQuaternion = new THREE.Quaternion();

  return {
    boneCount: bones.length,
    drivenBones: mappings.map(({ key }) => key),
    supported: mappings.length >= 4,
    update(result, projection, mirror, blend = 0.48) {
      const pose = result?.poseLandmarks?.[0];
      if (!pose?.length || !mappings.length) return;
      scene.updateMatrixWorld(true);
      for (const mapping of mappings) {
        const start = averageLandmarks(pose, mapping.start, projection, mirror);
        const end = averageLandmarks(pose, mapping.end, projection, mirror);
        if (!start || !end) continue;
        const desiredWorld = end.sub(start);
        if (desiredWorld.lengthSq() < 1e-7) continue;
        if (mapping.bone.parent) {
          parentWorldInverse.copy(mapping.bone.parent.matrixWorld).invert();
        } else {
          parentWorldInverse.identity();
        }
        const desiredParent = desiredWorld
          .normalize()
          .transformDirection(parentWorldInverse)
          .normalize();
        deltaQuaternion.setFromUnitVectors(mapping.restDirectionInParent, desiredParent);
        targetQuaternion.copy(deltaQuaternion).multiply(mapping.restQuaternion);
        mapping.bone.quaternion.slerp(targetQuaternion, blend);
        // Distal mappings in this same frame must see the newly driven parent,
        // especially upper-arm -> forearm and thigh -> shin chains.
        mapping.bone.updateMatrixWorld(true);
      }
      scene.updateMatrixWorld(true);
    },
  };
}

export function bodyCenterFromPose(pose, projection, mirror) {
  if (!pose?.length) return null;
  const shoulder = midpoint(
    landmarkPoint(pose[11], projection, mirror),
    landmarkPoint(pose[12], projection, mirror),
  );
  const hip = midpoint(
    landmarkPoint(pose[23], projection, mirror),
    landmarkPoint(pose[24], projection, mirror),
  );
  return midpoint(shoulder, hip);
}
