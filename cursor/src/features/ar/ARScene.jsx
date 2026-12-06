import { useEffect, useMemo, useRef, useState } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import * as THREE from 'three';
import { DRACOLoader } from 'three/examples/jsm/loaders/DRACOLoader.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { KTX2Loader } from 'three/examples/jsm/loaders/KTX2Loader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import { clone as cloneSkeleton } from 'three/examples/jsm/utils/SkeletonUtils.js';
import { landmarkPoint, OCCLUSION_SEGMENTS } from './arMath.js';
import { correctedNormalizedDimensions, getAxisCorrection } from './wearableFit.js';
import { createPoseRetargeter } from './wearableRetarget.js';

const DRACO_PATH = 'https://www.gstatic.com/draco/versioned/decoders/1.5.7/';
const BASIS_PATH = 'https://cdn.jsdelivr.net/npm/three@0.185.1/examples/jsm/libs/basis/';
const Y_AXIS = new THREE.Vector3(0, 1, 0);

function disposeSceneResources(root) {
  if (!root) return;
  const geometries = new Set();
  const materials = new Set();
  const textures = new Set();
  root.traverse((object) => {
    if (object.geometry?.dispose) geometries.add(object.geometry);
    const sources = Array.isArray(object.material) ? object.material : [object.material];
    sources.filter(Boolean).forEach((material) => {
      materials.add(material);
      Object.values(material).forEach((value) => {
        if (value?.isTexture) textures.add(value);
        else if (Array.isArray(value)) {
          value.filter((item) => item?.isTexture).forEach((texture) => textures.add(texture));
        }
      });
      Object.values(material.uniforms || {}).forEach((uniform) => {
        const value = uniform?.value;
        if (value?.isTexture) textures.add(value);
        else if (Array.isArray(value)) {
          value.filter((item) => item?.isTexture).forEach((texture) => textures.add(texture));
        }
      });
    });
  });
  textures.forEach((texture) => texture.dispose());
  materials.forEach((material) => material.dispose());
  geometries.forEach((geometry) => geometry.dispose());
}

function analyzeScene(scene) {
  scene.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(scene);
  const center = box.getCenter(new THREE.Vector3());
  const size = box.getSize(new THREE.Vector3());
  const values = [size.x, size.y, size.z];
  const primaryIndex = values.indexOf(Math.max(...values));
  const primaryAxis = ['x', 'y', 'z'][primaryIndex];
  const samples = [];
  const bones = new Set();
  let meshCount = 0;
  let skinnedMeshes = 0;
  const point = new THREE.Vector3();

  scene.traverse((object) => {
    if (object.isBone) bones.add(object);
    if (!object.isMesh || !object.geometry?.attributes?.position) return;
    meshCount += 1;
    if (object.isSkinnedMesh) {
      skinnedMeshes += 1;
      object.skeleton?.bones?.forEach((bone) => bones.add(bone));
    }
    const position = object.geometry.attributes.position;
    const stride = Math.max(1, Math.ceil(position.count / 320));
    for (let index = 0; index < position.count && samples.length < 12000; index += stride) {
      point.fromBufferAttribute(position, index).applyMatrix4(object.matrixWorld);
      samples.push(point.clone());
    }
  });

  const axisValue = (sample) => sample[primaryAxis];
  const min = box.min[primaryAxis];
  const max = box.max[primaryAxis];
  const span = Math.max(0.0001, max - min);
  const otherAxes = ['x', 'y', 'z'].filter((axis) => axis !== primaryAxis);
  const radial = (sample) => Math.hypot(
    sample[otherAxes[0]] - center[otherAxes[0]],
    sample[otherAxes[1]] - center[otherAxes[1]],
  );
  const low = samples.filter((sample) => axisValue(sample) <= min + span * 0.2);
  const high = samples.filter((sample) => axisValue(sample) >= max - span * 0.2);
  const averageRadius = (points) => points.length
    ? points.reduce((sum, sample) => sum + radial(sample), 0) / points.length
    : 0;
  // Wearables normally widen from cuff/base toward their visible end. This
  // sign lets a gauntlet's narrow cuff map toward the elbow automatically.
  const primaryDirection = averageRadius(low) <= averageRadius(high) ? 1 : -1;
  const sorted = [...values].sort((a, b) => b - a);
  return {
    dimensions: values,
    primaryAxis,
    primaryDirection,
    elongation: sorted[0] / Math.max(0.0001, sorted[1]),
    meshCount,
    skinnedMeshes,
    boneCount: bones.size,
    sampleCount: samples.length,
    box,
    center,
  };
}

function CameraRig() {
  const { camera, size } = useThree();
  useEffect(() => {
    const aspect = size.width / Math.max(1, size.height);
    camera.left = -aspect;
    camera.right = aspect;
    camera.top = 1;
    camera.bottom = -1;
    camera.near = 0.01;
    camera.far = 20;
    camera.position.set(0, 0, 5);
    camera.updateProjectionMatrix();
  }, [camera, size]);
  return null;
}

function TrackedModel({
  asset,
  transformRef,
  adjustments,
  fitProfile,
  mirror,
  onLoaded,
  onError,
}) {
  const group = useRef();
  const modelFrame = useRef();
  const { gl } = useThree();
  const [content, setContent] = useState(null);
  const [geometryInfo, setGeometryInfo] = useState(null);
  const mixer = useRef(null);
  const retargeter = useRef(null);
  const retargeting = useRef(false);
  const manualQuaternion = useMemo(() => new THREE.Quaternion(), []);
  const targetQuaternion = useMemo(() => new THREE.Quaternion(), []);
  const axisCorrection = useMemo(
    () => getAxisCorrection(fitProfile, geometryInfo),
    [fitProfile, geometryInfo],
  );
  const correctedDimensions = useMemo(
    () => correctedNormalizedDimensions(fitProfile, geometryInfo),
    [fitProfile, geometryInfo],
  );

  useEffect(() => {
    if (!asset) {
      setContent(null);
      setGeometryInfo(null);
      mixer.current?.stopAllAction();
      mixer.current = null;
      retargeter.current = null;
      retargeting.current = false;
      return undefined;
    }
    setContent(null);
    setGeometryInfo(null);
    mixer.current?.stopAllAction();
    mixer.current = null;
    retargeter.current = null;
    retargeting.current = false;
    let active = true;
    let loadedScene = null;
    const loader = new GLTFLoader(asset.manager);
    const draco = new DRACOLoader(asset.manager).setDecoderPath(DRACO_PATH);
    const ktx2 = new KTX2Loader(asset.manager).setTranscoderPath(BASIS_PATH).detectSupport(gl);
    loader.setDRACOLoader(draco);
    loader.setKTX2Loader(ktx2);
    loader.setMeshoptDecoder(MeshoptDecoder);

    loader.load(asset.entryUrl, (gltf) => {
      if (!active) {
        disposeSceneResources(gltf.scene);
        return;
      }
      try {
        const scene = cloneSkeleton(gltf.scene);
        loadedScene = scene;
        const analysis = analyzeScene(scene);
        const { box, center } = analysis;
        const size = box.getSize(new THREE.Vector3());
        const maxDimension = Math.max(size.x, size.y, size.z, 0.0001);
        scene.position.copy(center).multiplyScalar(-1 / maxDimension);
        scene.scale.setScalar(1 / maxDimension);
        scene.traverse((object) => {
          if (!object.isMesh) return;
          object.frustumCulled = false;
          object.castShadow = false;
          object.receiveShadow = false;
          const sources = Array.isArray(object.material) ? object.material : [object.material];
          const materials = sources.map((source) => {
            const material = source.clone();
            if ('envMapIntensity' in material) material.envMapIntensity = 1.2;
            material.transparent = material.transparent || material.opacity < 1;
            material.needsUpdate = true;
            return material;
          });
          object.material = Array.isArray(object.material) ? materials : materials[0];
        });
        if (gltf.animations?.length) {
          mixer.current = new THREE.AnimationMixer(scene);
          const idleClip = gltf.animations.find((clip) => /\b(?:idle|stand|default)\b/i.test(clip.name))
            || gltf.animations[0];
          mixer.current.clipAction(idleClip).play();
        }
        retargeter.current = createPoseRetargeter(scene);
        const info = {
          animations: gltf.animations?.length || 0,
          dimensions: size.toArray(),
          primaryAxis: analysis.primaryAxis,
          primaryDirection: analysis.primaryDirection,
          elongation: analysis.elongation,
          meshCount: analysis.meshCount,
          skinnedMeshes: analysis.skinnedMeshes,
          boneCount: Math.max(analysis.boneCount, retargeter.current.boneCount),
          drivenBones: retargeter.current.drivenBones,
          retargetable: retargeter.current.supported,
        };
        setContent(scene);
        setGeometryInfo(info);
        onLoaded?.(info);
      } catch (error) {
        mixer.current?.stopAllAction();
        mixer.current = null;
        retargeter.current = null;
        disposeSceneResources(loadedScene || gltf.scene);
        loadedScene = null;
        setContent(null);
        setGeometryInfo(null);
        onError?.(error);
      }
    }, undefined, (error) => {
      if (active) onError?.(error);
    });

    return () => {
      active = false;
      mixer.current?.stopAllAction();
      mixer.current = null;
      retargeter.current = null;
      retargeting.current = false;
      disposeSceneResources(loadedScene);
      loadedScene = null;
      draco.dispose();
      ktx2.dispose();
    };
  }, [asset, gl, onError, onLoaded]);

  useFrame((_, delta) => {
    const transform = transformRef.current;
    const shouldRetarget = fitProfile?.kind === 'suit' && retargeter.current?.supported;
    if (shouldRetarget && !retargeting.current) {
      content?.traverse((object) => {
        if (object.isSkinnedMesh) object.skeleton?.pose();
      });
      content?.updateMatrixWorld(true);
    }
    retargeting.current = Boolean(shouldRetarget);
    if (!shouldRetarget && !transform?.frozen) mixer.current?.update(delta);
    if (!group.current || !transform?.valid) {
      if (group.current) group.current.visible = false;
      return;
    }
    group.current.visible = true;
    const fittedScale = transform.scaleVector || new THREE.Vector3(transform.scale, transform.scale, transform.scale);
    const modelDepth = geometryInfo ? correctedDimensions.z : 0.3;
    const surfaceLift = adjustments.z + Math.max(0.008, fittedScale.z * modelDepth * 0.16);
    group.current.position.set(
      transform.position.x + adjustments.x,
      transform.position.y + adjustments.y,
      transform.position.z + surfaceLift,
    );
    manualQuaternion.setFromEuler(new THREE.Euler(
      THREE.MathUtils.degToRad(adjustments.rx),
      THREE.MathUtils.degToRad(adjustments.ry),
      THREE.MathUtils.degToRad(adjustments.rz),
      'XYZ',
    ));
    targetQuaternion.copy(transform.quaternion).multiply(manualQuaternion);
    group.current.quaternion.slerp(targetQuaternion, Math.min(1, delta * 22));
    group.current.scale.set(
      Math.max(0.001, fittedScale.x * adjustments.scale),
      Math.max(0.001, fittedScale.y * adjustments.scale),
      Math.max(0.001, fittedScale.z * adjustments.scale),
    );
    modelFrame.current?.quaternion.copy(axisCorrection);
    group.current.updateMatrixWorld(true);
    if (shouldRetarget) {
      retargeter.current.update(
        transform.rawResult,
        transform.projection,
        mirror,
        Math.min(0.72, delta * 18),
      );
    }
  });

  return (
    <group ref={group} renderOrder={2}>
      <group ref={modelFrame}>{content && <primitive object={content} />}</group>
    </group>
  );
}

function OcclusionRig({ trackingRef, enabled, mirror }) {
  const refs = useRef([]);
  const { size } = useThree();
  const vector = useMemo(() => new THREE.Vector3(), []);
  const midpoint = useMemo(() => new THREE.Vector3(), []);
  const quaternion = useMemo(() => new THREE.Quaternion(), []);

  useFrame(() => {
    const pose = trackingRef.current?.rawResult?.poseLandmarks?.[0];
    const projection = trackingRef.current?.projection || (size.width / Math.max(1, size.height));
    if (!enabled || !pose?.length) {
      refs.current.forEach((mesh) => { if (mesh) mesh.visible = false; });
      return;
    }
    const shoulderWidth = landmarkPoint(pose[11], projection, mirror)
      .distanceTo(landmarkPoint(pose[12], projection, mirror));
    OCCLUSION_SEGMENTS.forEach(([from, to], index) => {
      const mesh = refs.current[index];
      if (!mesh || !pose[from] || !pose[to]) return;
      const visible = Math.min(pose[from].visibility ?? 1, pose[to].visibility ?? 1) > 0.35;
      mesh.visible = visible;
      if (!visible) return;
      const a = landmarkPoint(pose[from], projection, mirror);
      const b = landmarkPoint(pose[to], projection, mirror);
      vector.copy(b).sub(a);
      const length = Math.max(0.001, vector.length());
      midpoint.copy(a).add(b).multiplyScalar(0.5);
      quaternion.setFromUnitVectors(Y_AXIS, vector.normalize());
      const radius = Math.max(0.018, shoulderWidth * (index >= 4 && index <= 7 ? 0.085 : 0.052));
      mesh.position.copy(midpoint);
      mesh.quaternion.copy(quaternion);
      mesh.scale.set(radius, length, radius);
      mesh.updateMatrix();
    });
  });

  return (
    <group renderOrder={-4}>
      {OCCLUSION_SEGMENTS.map((segment, index) => (
        <mesh
          // Segment indices are stable MediaPipe topology constants.
          key={`${segment[0]}-${segment[1]}`}
          ref={(node) => { refs.current[index] = node; }}
          renderOrder={-4}
        >
          <cylinderGeometry args={[1, 1, 1, 10, 1, false]} />
          <meshBasicMaterial
            colorWrite={false}
            depthWrite
            depthTest
            side={THREE.DoubleSide}
          />
        </mesh>
      ))}
    </group>
  );
}

export default function ARScene({
  asset,
  transformRef,
  adjustments,
  occlusion,
  mirror,
  fitProfile,
  onLoaded,
  onError,
}) {
  return (
    <Canvas
      className="ar-three"
      orthographic
      camera={{ position: [0, 0, 5], zoom: 1 }}
      dpr={[1, 1.5]}
      gl={{
        alpha: true,
        antialias: true,
        powerPreference: 'high-performance',
        outputColorSpace: THREE.SRGBColorSpace,
        toneMapping: THREE.ACESFilmicToneMapping,
        toneMappingExposure: 1.12,
      }}
      onCreated={({ gl }) => gl.setClearColor(0x000000, 0)}
    >
      <CameraRig />
      <ambientLight intensity={1.35} />
      <hemisphereLight args={['#f1e9ff', '#11101d', 1.55]} />
      <directionalLight position={[-3, 4, 6]} intensity={2.8} color="#ffffff" />
      <directionalLight position={[4, 1, 4]} intensity={1.8} color="#8c6cff" />
      <OcclusionRig
        trackingRef={transformRef}
        enabled={occlusion && fitProfile?.kind !== 'suit'}
        mirror={mirror}
      />
      <TrackedModel
        asset={asset}
        transformRef={transformRef}
        adjustments={adjustments}
        fitProfile={fitProfile}
        mirror={mirror}
        onLoaded={onLoaded}
        onError={onError}
      />
    </Canvas>
  );
}
