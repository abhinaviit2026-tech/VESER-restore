import * as THREE from '../cursor/node_modules/three/build/three.module.js';
import { GLTFLoader } from '../cursor/node_modules/three/examples/jsm/loaders/GLTFLoader.js';
import { OrbitControls } from '../cursor/node_modules/three/examples/jsm/controls/OrbitControls.js';

const container = document.getElementById('scene');
const status = document.getElementById('status');
const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.outputColorSpace = THREE.SRGBColorSpace;
container.appendChild(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color('#07121c');
const camera = new THREE.PerspectiveCamera(48, 1, 0.01, 10000);
camera.position.set(2, 1.4, 3);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
let fittedDistance = 0;
let lastPose = 0;
controls.addEventListener('change', () => {
  if (!fittedDistance || performance.now() - lastPose < 65) return;
  lastPose = performance.now();
  window.VesperModelPose?.publish(controls.getAzimuthalAngle(), controls.getPolarAngle(),
    camera.position.distanceTo(controls.target) / fittedDistance);
});
scene.add(new THREE.HemisphereLight(0xcdefff, 0x223344, 2.1));
const key = new THREE.DirectionalLight(0xffffff, 3);
key.position.set(4, 8, 5);
scene.add(key);
const fill = new THREE.DirectionalLight(0x60dfff, 1.2);
fill.position.set(-4, 2, -3);
scene.add(fill);

new GLTFLoader().load('/model.glb', gltf => {
  const model = gltf.scene;
  scene.add(model);
  const bounds = new THREE.Box3().setFromObject(model);
  const center = bounds.getCenter(new THREE.Vector3());
  const size = bounds.getSize(new THREE.Vector3());
  const radius = Math.max(size.x, size.y, size.z, 0.1);
  controls.target.copy(center);
  const aspect = Math.max(container.clientWidth / Math.max(container.clientHeight, 1), 0.1);
  const halfFov = THREE.MathUtils.degToRad(camera.fov / 2);
  const fitFov = Math.min(halfFov, Math.atan(Math.tan(halfFov) * aspect));
  fittedDistance = Math.max(bounds.getBoundingSphere(new THREE.Sphere()).radius, 0.05)
    / Math.sin(fitFov) * 1.12;
  camera.position.copy(new THREE.Vector3(1.5, .9, 1.8).normalize()
    .multiplyScalar(fittedDistance).add(center));
  camera.near = Math.max(radius / 1000, 0.001);
  camera.far = radius * 1000;
  camera.updateProjectionMatrix();
  controls.update();
  status.textContent = 'Drag to rotate · pinch to zoom';
}, undefined, error => { status.textContent = `Model could not be rendered: ${error.message || error}`; });

function resize() {
  const width = container.clientWidth, height = container.clientHeight;
  camera.aspect = width / Math.max(height, 1);
  camera.updateProjectionMatrix();
  renderer.setSize(width, height, false);
}
window.addEventListener('resize', resize);
resize();
function frame() { requestAnimationFrame(frame); controls.update(); renderer.render(scene, camera); }
frame();
