import * as THREE from 'three';

function viewportScale(camera) {
  return Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * Math.min(1, camera.aspect);
}

export function readModelView(controls, sphere) {
  const { object: camera, target } = controls;
  const { center, radius } = sphere;
  const theta = controls.getAzimuthalAngle();
  return [
    Math.atan2(Math.sin(theta), Math.cos(theta)),
    controls.getPolarAngle(),
    camera.position.distanceTo(target) * viewportScale(camera) / radius,
    (target.x - center.x) / radius,
    (target.y - center.y) / radius,
    (target.z - center.z) / radius,
  ];
}

export function applyModelView(controls, sphere, [theta, phi, zoom, x, y, z]) {
  const { object: camera, target } = controls;
  const { center, radius } = sphere;
  const offset = new THREE.Vector3().setFromSpherical(
    new THREE.Spherical(zoom * radius / viewportScale(camera), phi, theta).makeSafe(),
  );
  const { enableDamping, autoRotate } = controls;
  controls.enableDamping = false;
  controls.autoRotate = false;
  // Clear any previous local inertia before setting the remote camera.
  controls.update();
  target.set(x, y, z).multiplyScalar(radius).add(center);
  camera.position.copy(target).add(offset);
  controls.update();
  controls.enableDamping = enableDamping;
  controls.autoRotate = autoRotate;
}

export function modelViewChanged(previous, current) {
  return previous && current.some((value, i) => Math.abs(value - previous[i]) > 0.00001);
}
