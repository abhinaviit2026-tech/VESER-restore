import { Suspense, useEffect, useLayoutEffect, useRef } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { Bounds, Environment, Grid, OrbitControls, useGLTF } from '@react-three/drei';
import * as THREE from 'three';
import { request, sendEvent, subscribe, subscribeEvents } from '../../vesperSocket.js';
import { applyModelView, modelViewChanged, readModelView } from './modelViewPose.js';

function Model({url,wireframe,geometry}) {
  const {scene}=useGLTF(url);
  useLayoutEffect(() => {
    const sphere = new THREE.Box3().setFromObject(scene).getBoundingSphere(new THREE.Sphere());
    sphere.radius = Math.max(sphere.radius, 0.05);
    const current = { sphere, settledAt: performance.now() + 1050 };
    geometry.current = current;
    return () => { if (geometry.current === current) geometry.current = null; };
  }, [scene, geometry]);
  useEffect(()=>{scene.traverse(o=>{if(o.isMesh){
    const materials=Array.isArray(o.material)?o.material:[o.material];
    o.material=materials.map(source=>{const material=source.clone();material.wireframe=wireframe;material.envMapIntensity=1.35;material.needsUpdate=true;return material});
    if(o.material.length===1)o.material=o.material[0];
  }})},[scene,wireframe]);
  return <primitive object={scene}/>;
}
export function moveModelView(orbit, { yaw = 0, zoom = 1 }) {
  if (!orbit) return;
  const camera = orbit.object;
  const offset = new THREE.Vector3().subVectors(camera.position, orbit.target);
  const view = new THREE.Spherical().setFromVector3(offset);
  view.theta += yaw;
  view.radius = THREE.MathUtils.clamp(
    view.radius * zoom,
    Math.max(orbit.minDistance, camera.near * 2),
    Math.min(orbit.maxDistance, camera.far / 2),
  );
  camera.position.copy(offset.setFromSpherical(view.makeSafe()).add(orbit.target));
  orbit.update();
}

function SyncedOrbit({ controls, geometry, jobId, hands, onHandStatus, resetKey }) {
  const { camera } = useThree();
  const sync = useRef({ pending: null, last: null, nextSend: 0 });
  useEffect(() => {
    sync.current = { pending: null, last: null, nextSend: 0 };
    const receive = subscribeEvents(event => {
      if (event.type === 'model_view_pose' && event.job_id === jobId)
        sync.current.pending = event.pose;
    });
    let joined = false;
    const connection = subscribe(({ connected }) => {
      if (connected && !joined) joined = sendEvent('model_view_subscribe', { job_id: jobId });
      if (!connected) joined = false;
    });
    return () => {
      receive();
      connection();
      if (joined) sendEvent('model_view_unsubscribe', { job_id: jobId });
    };
  }, [jobId]);
  useFrame(() => {
    const model = geometry.current;
    const orbit = controls.current;
    if (!model || !orbit) return;
    const state = sync.current;
    const now = performance.now();
    if (now < model.settledAt) return;
    if (state.pending) {
      applyModelView(orbit, model.sphere, state.pending);
      state.pending = null;
      state.last = readModelView(orbit, model.sphere);
      return;
    }
    if (now < state.nextSend) return;
    state.nextSend = now + 45;
    const pose = readModelView(orbit, model.sphere);
    if (!state.last || (modelViewChanged(state.last, pose) && sendEvent('model_view_pose', { job_id: jobId, pose })))
      state.last = pose;
  });
  useEffect(() => {
    let fittedDistance;
    const relative = new THREE.Vector3();
    const spherical = new THREE.Spherical();
    return subscribeEvents(event => {
      const orbit = controls.current;
      if (!orbit) return;
      if (event.type === 'mobile_model_pose' && event.job_id === jobId) {
        fittedDistance ??= camera.position.distanceTo(orbit.target);
        spherical.set(fittedDistance * event.orbit[2], event.orbit[1], event.orbit[0]);
      } else if (hands && event.type === 'designforge_hand_motion') {
        if (!Number.isFinite(event.dx) || !Number.isFinite(event.dy)) return;
        // Lock to the dominant axis so a small diagonal wobble doesn't also zoom or rotate.
        if (Math.abs(event.dx) >= Math.abs(event.dy)) {
          moveModelView(orbit, { yaw: -event.dx * 5 });
        } else {
          moveModelView(orbit, { zoom: Math.exp(event.dy * 4) });
        }
        return;
      } else return;
      camera.position.copy(relative.setFromSpherical(spherical.makeSafe()).add(orbit.target));
      orbit.update();
    });
  }, [camera, controls, jobId, hands, resetKey]);
  useEffect(() => {
    if (!hands) return;
    let active = true;
    let pending = false;
    const enable = async () => {
      if (pending) return;
      pending = true;
      try {
        await request('designforge_hand_control', { enabled: true });
        if (active) onHandStatus('Camera hand tracking active');
      } catch (error) {
        if (active) onHandStatus(error.message);
      } finally {
        pending = false;
      }
    };
    enable();
    const timer = setInterval(enable, 1500);
    return () => {
      active = false;
      clearInterval(timer);
      request('designforge_hand_control', { enabled: false }).catch(() => {});
    };
  }, [hands, onHandStatus]);
  return null;
}

export default function DesignForgeViewer({url,wireframe,rotate,grid,resetKey,jobId,hands,onHandStatus,controls}) {
  const geometry = useRef(null);
  useEffect(()=>controls.current?.reset(),[resetKey]);
  return <Canvas camera={{position:[8,-11,7],fov:42}} gl={{antialias:true,outputColorSpace:THREE.SRGBColorSpace,toneMapping:THREE.ACESFilmicToneMapping,toneMappingExposure:1.25}}>
    <color attach="background" args={['#090b12']}/><ambientLight intensity={.45}/><directionalLight position={[5,-5,10]} intensity={3.2}/><directionalLight position={[-5,2,4]} intensity={1.4} color="#9ab8ff"/>
    <Suspense fallback={null}><Bounds key={`${url}-${resetKey}`} fit clip observe margin={1.18}><Model url={url} wireframe={wireframe} geometry={geometry}/></Bounds><Environment preset="studio" environmentIntensity={1.25}/></Suspense>
    {grid&&<Grid infiniteGrid fadeDistance={35} sectionColor="#6558ff" cellColor="#24283b"/>}
    <OrbitControls ref={controls} makeDefault autoRotate={rotate} autoRotateSpeed={1.2} enablePan enableZoom/>
    <SyncedOrbit controls={controls} geometry={geometry} jobId={jobId} hands={hands} onHandStatus={onHandStatus} resetKey={resetKey}/>
  </Canvas>;
}
