import { Suspense, useMemo, useRef } from 'react';
import { Canvas, useFrame } from '@react-three/fiber';
import * as THREE from 'three';
import Orb from './Orb.jsx';

export const HOME_VISUAL_VARIANTS = [
  'orb',
  'rose',
  'natural',
  'brain',
  'helix',
  'sphere',
  'waba',
];

const LAST_VISUAL_KEY = 'vesper:last-home-visual';

export function selectHomeVisual(search = window.location.search, storage = window.localStorage) {
  const forced = new URLSearchParams(search).get('homeVisual')?.toLowerCase();
  if (HOME_VISUAL_VARIANTS.includes(forced)) return forced;

  let last = null;
  try {
    last = storage.getItem(LAST_VISUAL_KEY);
  } catch {
    // Storage can be disabled in private/locked-down browser contexts.
  }

  const choices = HOME_VISUAL_VARIANTS.filter((variant) => variant !== last);
  const selected = choices[Math.floor(Math.random() * choices.length)];
  try {
    storage.setItem(LAST_VISUAL_KEY, selected);
  } catch {
    // Random selection still works when storage is unavailable.
  }
  return selected;
}

function getParticleBudget() {
  const mobile = window.matchMedia?.('(max-width: 720px)').matches;
  const memory = navigator.deviceMemory || 8;
  const cores = navigator.hardwareConcurrency || 8;
  if (mobile || memory <= 4 || cores <= 4) return 5000;
  if (window.innerWidth >= 1440 && memory >= 8 && cores >= 8) return 12000;
  return 8000;
}

function latLon(lat, lon, radius, spin) {
  const phi = THREE.MathUtils.degToRad(90 - lat);
  const lambda = THREE.MathUtils.degToRad(lon) + spin;
  return [
    radius * Math.sin(phi) * Math.cos(lambda),
    radius * Math.cos(phi),
    radius * Math.sin(phi) * Math.sin(lambda),
  ];
}

const ROUTES = [
  [40.7, -74, 51.5, 0],
  [10, 15, 13, -59],
  [51.5, 0, -34, 18],
  [23.6, 58.6, 11.2, 75.8],
  [31, 121, 37.7, -122],
  [30, 32.5, 12.8, 45],
  [59.9, 10.7, 70, 60],
  [-34, 18, -33.9, 151],
];
const ROUTE_HUES = [0.58, 0.09, 0.02, 0.55, 0.5, 0.47, 0.17, 0.35];

function setParticle(variant, index, count, time, target, color) {
  const n = index / count;
  const golden = 2.399963229728653;

  if (variant === 'rose') {
    const angle = n * Math.PI * 10;
    const layer = (n - 0.5) * 2;
    const rose = Math.cos(7 * angle);
    const radius = 22 * (0.15 + 0.85 * Math.abs(rose));
    const twist = angle + time * 0.35 + layer * 1.2;
    const spread = 1 - 0.45 * Math.abs(layer);
    target.set(
      radius * spread * Math.cos(twist),
      7.7 * layer + 2.6 * rose * Math.sin(angle * 0.5 + time * 0.35),
      radius * spread * Math.sin(twist),
    );
    color.setHSL((0.93 + 0.04 * rose + 0.02 * Math.sin(twist) + 1) % 1, 0.9, 0.46 + 0.2 * Math.abs(rose));
    return;
  }

  if (variant === 'natural') {
    const theta = index * golden + time * 0.25;
    const arm = n * Math.PI * 8;
    const radiusBase = Math.sqrt(n) * 23;
    const waveA = Math.sin(theta * 2 + time * 0.8);
    const waveB = Math.cos(theta * 3 - time * 0.6);
    const waveC = Math.sin(arm * 2 + time);
    const radius = radiusBase * (1 + 0.25 * waveA + 0.075 * waveB);
    const swirl = theta + radius * 0.0225 + 0.5 * waveC;
    target.set(
      Math.cos(swirl) * radius + Math.sin(theta * 4 + time) * radius * 0.075,
      (radiusBase - 11.5) * 0.8 + Math.sin(theta * 1.5 + time * 0.7) * 4.1 + waveA * 0.92,
      Math.sin(swirl) * radius + Math.cos(theta * 5 - time) * radius * 0.075,
    );
    const energy = 0.5 + 0.5 * Math.sin(radius * 0.22 - time * 1.2 + waveB);
    color.setHSL((0.58 + 0.18 * Math.sin(theta * 0.15 + time * 0.1) + 0.08 * energy + 1) % 1, 0.82, 0.35 + 0.42 * energy);
    return;
  }

  if (variant === 'brain') {
    const side = index % 2 === 0 ? -1 : 1;
    const h = n * 2 - 1;
    const angle = index * golden;
    const lobe = Math.sqrt(Math.max(0, 1 - h * h));
    const foldA = Math.sin(angle * 3 + h * 8 + time * 0.72);
    const foldB = Math.cos(angle * 5 - h * 5 - time * 0.54);
    const foldC = Math.sin(angle * 8 + time * 1.26);
    const brainTop = 1 - Math.max(0, -h) * 0.42;
    const brainBase = 1 - Math.max(0, h + 0.25) * 0.12;
    const radius = 24 * lobe * brainTop * brainBase * (0.72 + 0.18 * foldA + 0.08 * foldB);
    const x = side * (2.9 + Math.abs(h) * 1.6) + Math.cos(angle) * radius * 0.72;
    const y = h * 17.3 + foldB * 1.6;
    const z = Math.sin(angle) * 18 * (0.35 + lobe * 0.65) + foldC * 2.75;
    const firing = Math.pow(Math.max(0, Math.sin(time * 4.5 + n * 60 + foldA * 2) * Math.sin(time * 6.3 - Math.abs(x) * 0.22 + y * 0.08)), 8) * 0.55;
    target.set(x + Math.sin(time * 2.25 + n * 30) * firing * 6.5, y + Math.cos(time * 1.9 + n * 24) * firing * 3.9, z + Math.sin(time * 3 + n * 18) * firing * 6.5);
    const hue = (0.56 + 0.18 * Math.sin(n * 12 + time * 0.63)) * (1 - firing) + (0.08 + 0.42 * Math.sin(n * 40 + time * 3.6)) * firing;
    color.setHSL((hue + 1) % 1, 0.48 + firing * 0.52, 0.2 + firing * 0.68 + lobe * 0.08);
    return;
  }

  if (variant === 'helix') {
    const angle = index * 0.05 + time * 0.12;
    target.set(Math.cos(angle) * 13, (n - 0.5) * 29, Math.sin(angle) * 13);
    color.setHSL((n + time * 0.02) % 1, 1, 0.55);
    return;
  }

  if (variant === 'sphere') {
    const phi = Math.acos(-1 + 2 * n);
    const theta = Math.sqrt(count * Math.PI) * phi + time * 0.18;
    target.set(18 * Math.cos(theta) * Math.sin(phi), 18 * Math.sin(theta) * Math.sin(phi), 18 * Math.cos(phi));
    color.setHSL(0.44 + 0.05 * Math.sin(phi * 5 + time), 1, 0.48 + 0.18 * Math.sin(theta));
    return;
  }

  // World-water routes: the supplied Waba coast groups plus eight flowing routes.
  const coastEnd = 0.35;
  const spin = time * 0.036;
  if (n < coastEnd) {
    const coastN = n / coastEnd;
    const segment = Math.floor(coastN * 5);
    const angle = ((coastN * 5) % 1) * Math.PI * 2;
    const lats = [40 * Math.cos(angle) - 10, 22.5 * Math.cos(angle) + 20, -5 + 35 * Math.cos(angle), 25 + 21 * Math.cos(angle), -72 + Math.sin(angle * 6) * 4];
    const lons = [-80 + 25 * Math.sin(angle) + 12 * Math.sin(angle * 3), 15 + 30 * Math.sin(angle) + 8 * Math.sin(angle * 2), 22 + 20 * Math.sin(angle) + 6 * Math.sin(angle * 4), 115 + 40 * Math.sin(angle) + 15 * Math.sin(angle * 3), angle * 180 / Math.PI - 180];
    const shimmer = Math.sin(coastN * 200 + time * 1.5) * 0.048;
    target.fromArray(latLon(lats[segment], lons[segment], 14 * (1 + shimmer), spin));
    color.setHSL(0.58, 0.46, 0.56 + Math.abs(shimmer) * 2);
    return;
  }

  const routeProgress = (n - coastEnd) / (1 - coastEnd);
  const routeIndex = Math.min(7, Math.floor(routeProgress * 8));
  const routeN = (routeProgress * 8) % 1;
  const flow = (routeN + time * 0.096) % 1;
  const route = ROUTES[routeIndex];
  const lat = THREE.MathUtils.lerp(route[0], route[2], flow);
  const lon = THREE.MathUtils.lerp(route[1], route[3], flow);
  const lift = Math.sin(flow * Math.PI) * 0.32 + 1.02;
  const scatter = Math.sin(routeN * 314.15) * 0.12;
  target.fromArray(latLon(lat, lon, 14 * lift, spin)).addScalar(scatter);
  color.setHSL(ROUTE_HUES[routeIndex], 0.92, 0.32 + Math.pow(Math.sin(flow * Math.PI), 1.5) * 0.58);
}

function ParticleSwarm({ variant, voiceState, amplitude }) {
  const mesh = useRef(null);
  const group = useRef(null);
  const count = useMemo(getParticleBudget, []);
  const dummy = useMemo(() => new THREE.Object3D(), []);
  const target = useMemo(() => new THREE.Vector3(), []);
  const color = useMemo(() => new THREE.Color(), []);
  const current = useMemo(() => new Float32Array(count * 3), [count]);
  const smooth = useRef({ amplitude: 0, scale: 1 });
  const particleSize = variant === 'waba' ? 0.12 : variant === 'sphere' ? 0.13 : 0.16;

  useFrame((state, delta) => {
    if (!mesh.current || !group.current) return;
    const elapsed = state.clock.elapsedTime;
    const thinking = voiceState === 'thinking';
    const listening = voiceState === 'listening';
    const speaking = voiceState === 'speaking';
    const motion = thinking ? 1.65 : listening ? 0.82 : speaking ? 1.2 : 0.62;
    const time = elapsed * motion;

    smooth.current.amplitude = THREE.MathUtils.damp(smooth.current.amplitude, speaking ? Math.min(Number(amplitude) || 0, 1) : 0, 10, delta);
    let scaleTarget = 1 + Math.sin(elapsed * 0.85) * 0.008;
    if (listening) scaleTarget = 1.025 + Math.sin(elapsed * 2.1) * 0.025;
    if (thinking) scaleTarget = 1.055 + Math.sin(elapsed * 3.8) * 0.026;
    if (speaking) scaleTarget = 1 + smooth.current.amplitude * 0.16;
    smooth.current.scale = THREE.MathUtils.damp(smooth.current.scale, scaleTarget, 9, delta);
    group.current.scale.setScalar(smooth.current.scale);
    group.current.rotation.y += delta * (thinking ? 0.24 : 0.07);
    group.current.rotation.x = Math.sin(elapsed * 0.16) * 0.08;

    for (let index = 0; index < count; index += 1) {
      setParticle(variant, index, count, time, target, color);
      const offset = index * 3;
      if (current[offset] === 0 && current[offset + 1] === 0 && current[offset + 2] === 0) {
        current[offset] = target.x;
        current[offset + 1] = target.y;
        current[offset + 2] = target.z;
      } else {
        current[offset] = THREE.MathUtils.lerp(current[offset], target.x, 0.12);
        current[offset + 1] = THREE.MathUtils.lerp(current[offset + 1], target.y, 0.12);
        current[offset + 2] = THREE.MathUtils.lerp(current[offset + 2], target.z, 0.12);
      }
      dummy.position.set(current[offset], current[offset + 1], current[offset + 2]);
      dummy.rotation.set(index * 0.013, index * 0.021 + time * 0.05, 0);
      dummy.updateMatrix();
      mesh.current.setMatrixAt(index, dummy.matrix);
      mesh.current.setColorAt(index, color);
    }
    mesh.current.instanceMatrix.needsUpdate = true;
    if (mesh.current.instanceColor) mesh.current.instanceColor.needsUpdate = true;
  });

  return (
    <group ref={group}>
      <instancedMesh ref={mesh} args={[null, null, count]} frustumCulled={false}>
        <tetrahedronGeometry args={[particleSize, 0]} />
        <meshBasicMaterial
          vertexColors
          toneMapped={false}
          transparent
          opacity={0.92}
          blending={THREE.AdditiveBlending}
          depthWrite={false}
        />
      </instancedMesh>
    </group>
  );
}

function ParticleVisual(props) {
  const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
  return (
    <div className="particle-home-visual" aria-hidden="true">
      <Canvas dpr={dpr} camera={{ position: [0, 0, 58], fov: 46 }} gl={{ alpha: true, antialias: false, powerPreference: 'high-performance' }}>
        <Suspense fallback={null}>
          <ParticleSwarm {...props} />
        </Suspense>
      </Canvas>
    </div>
  );
}

/** Shared home visual contract: variant, voiceState, amplitude and onActivate. */
export default function HomeVisual({ variant, voiceState, amplitude, onActivate }) {
  const thinking = voiceState === 'thinking';
  const listening = voiceState === 'listening';
  const speaking = voiceState === 'speaking';
  const orbScale = speaking ? 1 + Math.min(Number(amplitude) || 0, 1) * 0.14 : 1;

  return (
    <div
      className={`orb-layer home-visual home-visual--${variant} ${variant === 'orb' && listening ? 'orb-layer--listening' : ''}`}
      style={variant === 'orb' ? { transform: `translate(-50%, -50%) scale(${orbScale})` } : undefined}
      onClick={onActivate}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onActivate();
        }
      }}
      role="button"
      tabIndex={0}
      data-home-visual={variant}
      aria-label={voiceState === 'idle' ? 'Start Gemini Live voice' : 'Stop Gemini Live voice'}
    >
      {variant === 'orb' ? (
        <Orb
          hue={265}
          hoverIntensity={thinking ? 0.6 : 0.35}
          rotateOnHover
          forceHoverState={thinking}
          backgroundColor="#000000"
        />
      ) : (
        <ParticleVisual variant={variant} voiceState={voiceState} amplitude={amplitude} />
      )}
    </div>
  );
}
