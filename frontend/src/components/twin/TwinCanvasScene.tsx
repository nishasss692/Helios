import { Line, OrbitControls, PerformanceMonitor } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import {
  interpolatedRadiusAu,
  scalePositionAu,
  scaleRadiusAu,
  selectQualityTier,
  type DistanceScaleMode,
  type QualityTier,
} from "../../lib/helpers";
import type {
  BodiesStatePayload,
  CmeItem,
  EnsemblePoint,
  EnsembleSummary,
  EnsembleTrack,
  GeometrySeries,
} from "../../types";
import { DaisPlatform } from "./DaisPlatform";
import { OrbitRings } from "./OrbitRings";
import { EarthPlanetSystem, MarsPlanetSystem } from "./PlanetSystem";
import { PostEffects } from "./PostEffects";
import { SolarSystemBackdrop } from "./SolarSystemBackdrop";
import { SunShaderMesh } from "./SunShaderMesh";
import { Twin3DCallouts } from "./TwinHudOverlay";

export type CameraPreset = "cinematic" | "top" | "link";

function CameraController({
  preset,
  earthPos,
  marsPos,
  reducedMotion,
  drawerOpen,
}: {
  preset: CameraPreset;
  earthPos: [number, number, number];
  marsPos: [number, number, number];
  reducedMotion: boolean;
  drawerOpen: boolean;
}) {
  const { camera } = useThree();
  const initializedRef = useRef(false);
  const transitioningRef = useRef(false);
  const targetVec = useMemo(() => new THREE.Vector3(), []);
  const lookTarget = useMemo(() => new THREE.Vector3(), []);

  const basePos = useMemo<[number, number, number]>(() => {
    if (preset === "top") return [0, 21, 0.01];
    if (preset === "link") {
      return [
        (earthPos[0] + marsPos[0]) * 0.5,
        8.5,
        (earthPos[2] + marsPos[2]) * 0.5 + 11.5,
      ];
    }
    const alpha = Math.atan2(earthPos[2], earthPos[0]);
    const theta = alpha - 1.18;
    const radius = 13.6;
    return [Math.cos(theta) * radius, 3.6, Math.sin(theta) * radius];
  }, [preset, earthPos, marsPos]);

  useEffect(() => {
    targetVec.set(...basePos);
    if (drawerOpen) {
      // Shift lookAt target along camera-right so the solar system centers in the left open canvas
      const forward = new THREE.Vector3(-basePos[0], 0, -basePos[2]).normalize();
      const right = new THREE.Vector3().crossVectors(forward, new THREE.Vector3(0, 1, 0)).normalize();
      lookTarget.copy(right).multiplyScalar(2.4);
      targetVec.addScaledVector(right, 2.4);
    } else {
      lookTarget.set(0, 0, 0);
    }
    if (!initializedRef.current || reducedMotion) {
      camera.position.copy(targetVec);
      camera.lookAt(lookTarget);
      initializedRef.current = true;
      transitioningRef.current = false;
    } else {
      transitioningRef.current = true;
    }
  }, [camera, basePos, targetVec, lookTarget, drawerOpen, reducedMotion]);

  useFrame(() => {
    if (!transitioningRef.current) return;
    camera.position.lerp(targetVec, 0.16);
    if (camera.position.length() < 10) {
      camera.position.setLength(12);
    }
    camera.lookAt(lookTarget);
    if (camera.position.distanceTo(targetVec) < 0.08) {
      camera.position.copy(targetVec);
      transitioningRef.current = false;
    }
  });

  return null;
}

function EnsembleInstancedPoints({
  points,
  rMedianAu,
  scaleMode,
  reducedMotion,
}: {
  points: EnsemblePoint[];
  rMedianAu: number;
  scaleMode: DistanceScaleMode;
  reducedMotion: boolean;
}) {
  const meshRef = useRef<THREE.InstancedMesh>(null);
  const dummy = useMemo(() => new THREE.Object3D(), []);
  const color = useMemo(() => new THREE.Color(), []);

  const baseCoords = useMemo(() => {
    const medianArrH =
      points.reduce((acc, p) => acc + p.arrival_hours, 0) / Math.max(points.length, 1);
    const phiGolden = 0.61803398875;
    return points.map((pt, idx) => {
      const ratio = medianArrH > 0 ? medianArrH / Math.max(pt.arrival_hours, 1) : 1;
      const rAu = Math.max(0.22, Math.min(2.0, rMedianAu * ratio));
      const rScene = scaleRadiusAu(rAu, scaleMode);
      const lonRad = (pt.cme_lon_deg * Math.PI) / 180;
      const latRad = (pt.cme_lat_deg * Math.PI) / 180;
      // Evenly distributed quasi-random fan across the CME cone
      const u1 = ((idx * phiGolden) % 1) - 0.5;
      const u2 = (((idx + 7) * 0.7548776662) % 1) - 0.5;
      const halfRad = (pt.half_angle_deg * Math.PI) / 180;
      const theta = lonRad + u1 * halfRad * 1.45;
      const phi = latRad + u2 * halfRad * 0.65;
      return {
        ux: Math.cos(phi) * Math.cos(theta),
        uy: Math.sin(phi),
        uz: -Math.cos(phi) * Math.sin(theta),
        rScene,
        scale: pt.is_hit ? 0.95 : 0.65,
        phase: (idx * 0.37) % (Math.PI * 2),
        hex: pt.is_hit ? "#00c8e6" : pt.is_flank ? "#f59e0b" : "#94a3b8",
      };
    });
  }, [points, rMedianAu, scaleMode]);

  useEffect(() => {
    const mesh = meshRef.current;
    if (!mesh) return;
    baseCoords.forEach((b, idx) => {
      dummy.position.set(b.ux * b.rScene, b.uy * b.rScene, b.uz * b.rScene);
      dummy.scale.setScalar(b.scale);
      dummy.updateMatrix();
      mesh.setMatrixAt(idx, dummy.matrix);
      color.set(b.hex);
      mesh.setColorAt(idx, color);
    });
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  }, [baseCoords, dummy, color]);

  useFrame(({ clock }) => {
    if (reducedMotion) return;
    const mesh = meshRef.current;
    if (!mesh || baseCoords.length === 0) return;
    const t = clock.getElapsedTime();
    for (let idx = 0; idx < baseCoords.length; idx += 1) {
      const b = baseCoords[idx];
      const streamOffset = ((t * 0.25 + b.phase) % 1) * 0.12;
      const r = b.rScene * (0.94 + streamOffset);
      dummy.position.set(b.ux * r, b.uy * r, b.uz * r);
      dummy.scale.setScalar(b.scale);
      dummy.updateMatrix();
      mesh.setMatrixAt(idx, dummy.matrix);
    }
    mesh.instanceMatrix.needsUpdate = true;
  });

  if (points.length === 0) return null;
  return (
    <instancedMesh ref={meshRef} args={[undefined, undefined, points.length]}>
      <sphereGeometry args={[0.022, 6, 6]} />
      <meshBasicMaterial transparent opacity={0.82} />
    </instancedMesh>
  );
}

function CmeShell({
  radiusAu,
  halfAngleDeg,
  lonDeg,
  latDeg,
  scaleMode,
}: {
  radiusAu: { p05: number; p50: number; p95: number };
  halfAngleDeg: number;
  lonDeg: number;
  latDeg: number;
  scaleMode: DistanceScaleMode;
}) {
  const halfRad = Math.min(Math.PI / 2.2, Math.max(0.1, (halfAngleDeg * Math.PI) / 180));
  const lonRad = (lonDeg * Math.PI) / 180;
  const latRad = (latDeg * Math.PI) / 180;
  const r50 = scaleRadiusAu(radiusAu.p50, scaleMode);
  const r95 = scaleRadiusAu(radiusAu.p95, scaleMode);
  const coneRadius50 = r50 * Math.tan(halfRad);
  const coneRadius95 = r95 * Math.tan(halfRad);

  if (r50 <= 0.05) return null;

  return (
    <group rotation={[0, lonRad, latRad]}>
      {/* Subtle translucent flat-cyan wedge */}
      <mesh position={[r50 / 2, 0, 0]} rotation={[0, 0, Math.PI / 2]}>
        <coneGeometry args={[coneRadius50, r50, 32, 1, true]} />
        <meshBasicMaterial
          color="#00c8e6"
          transparent
          opacity={0.085}
          side={THREE.DoubleSide}
          depthWrite={false}
        />
      </mesh>
      {/* Crisp thin outer boundary lines (p95 envelope) */}
      <Line
        points={[
          [0, 0, 0],
          [r95, 0, coneRadius95],
        ]}
        color="#00c8e6"
        lineWidth={1}
        transparent
        opacity={0.55}
      />
      <Line
        points={[
          [0, 0, 0],
          [r95, 0, -coneRadius95],
        ]}
        color="#00c8e6"
        lineWidth={1}
        transparent
        opacity={0.55}
      />
      <Line
        points={[
          [0, 0, 0],
          [r95, coneRadius95, 0],
        ]}
        color="#f59e0b"
        lineWidth={1}
        transparent
        opacity={0.45}
      />
      <Line
        points={[
          [0, 0, 0],
          [r95, -coneRadius95, 0],
        ]}
        color="#f59e0b"
        lineWidth={1}
        transparent
        opacity={0.45}
      />
      {/* Directional instrument vectors radiating inside the CME wedge */}
      {[-0.5, -0.25, 0, 0.25, 0.5].map((frac, i) => (
        <Line
          key={`vec-${i}`}
          points={[
            [r50 * 0.22, 0, frac * coneRadius50 * 0.22],
            [r50 * 0.88, 0, frac * coneRadius50 * 0.88],
          ]}
          color="#00c8e6"
          lineWidth={0.9}
          transparent
          opacity={0.35}
        />
      ))}
    </group>
  );
}

export default function TwinCanvasScene({
  clock,
  earthPos,
  marsPos,
  moonPos,
  stereoPos,
  geometryOrbits,
  geometryEarth,
  geometryMars,
  activeTrack,
  activePoints,
  activeEnsemble,
  bodiesState,
  cmes,
  linkColor,
  occluded,
  scaleMode,
  trueScale,
  quality,
  onQualityChange,
  cameraPreset,
  reducedMotion,
  drawerOpen,
}: {
  clock: string;
  earthPos: [number, number, number];
  marsPos: [number, number, number];
  moonPos: [number, number, number] | null;
  stereoPos: [number, number, number];
  geometryOrbits?: { earth: GeometrySeries; mars: GeometrySeries };
  geometryEarth: GeometrySeries;
  geometryMars: GeometrySeries;
  activeTrack: EnsembleTrack;
  activePoints: EnsemblePoint[];
  activeEnsemble: EnsembleSummary;
  bodiesState?: BodiesStatePayload;
  cmes: CmeItem[];
  linkColor: string;
  occluded: boolean;
  scaleMode: DistanceScaleMode;
  trueScale: boolean;
  quality: QualityTier;
  onQualityChange: (q: QualityTier) => void;
  cameraPreset: CameraPreset;
  reducedMotion: boolean;
  drawerOpen: boolean;
}) {
  const cmeRadius = useMemo(
    () => interpolatedRadiusAu(activeTrack.track, clock),
    [activeTrack.track, clock],
  );
  const lonDeg = activeTrack.direction.lon_deg ?? 0;
  const latDeg = activeTrack.direction.lat_deg ?? 0;
  const halfAngleDeg = activeTrack.direction.half_angle_deg ?? 35;

  return (
    <Canvas
      camera={{ position: [0, 5.4, 15.8], fov: 45 }}
      gl={{ preserveDrawingBuffer: true, antialias: quality !== "low" }}
    >
      <PerformanceMonitor
        onIncline={() => onQualityChange(selectQualityTier(60, reducedMotion))}
        onDecline={({ fps }) => onQualityChange(selectQualityTier(fps, reducedMotion))}
      />
      <color attach="background" args={["#05080d"]} />
      <ambientLight intensity={0.22} />
      <pointLight position={[0, 0, 0]} intensity={145} color="#fff7ed" />

      <CameraController
        preset={cameraPreset}
        earthPos={earthPos}
        marsPos={marsPos}
        reducedMotion={reducedMotion}
        drawerOpen={drawerOpen}
      />

      {/* Actual deep-space solar system backdrop */}
      <SolarSystemBackdrop reducedMotion={reducedMotion} />
      <DaisPlatform quality={quality} />
      <OrbitRings
        geometryOrbits={geometryOrbits}
        fallbackEarth={geometryEarth}
        fallbackMars={geometryMars}
        scaleMode={scaleMode}
      />

      <SunShaderMesh radius={trueScale ? 0.25 : 1.85} reducedMotion={reducedMotion} />
      <EarthPlanetSystem
        position={earthPos}
        moonPos={moonPos}
        trueScale={trueScale}
        reducedMotion={reducedMotion}
      />
      <MarsPlanetSystem
        position={marsPos}
        trueScale={trueScale}
        reducedMotion={reducedMotion}
      />

      {/* STEREO-A spacecraft marker */}
      <mesh position={stereoPos}>
        <octahedronGeometry args={[0.13, 0]} />
        <meshBasicMaterial color="#34d399" />
      </mesh>

      {/* Earth-to-Mars risk beam */}
      <Line
        points={[earthPos, marsPos]}
        color={occluded ? "#64748b" : linkColor}
        lineWidth={2.4}
        dashed={occluded}
        dashSize={0.3}
        gapSize={0.25}
      />

      {cmeRadius && (
        <>
          <CmeShell
            radiusAu={cmeRadius}
            halfAngleDeg={halfAngleDeg}
            lonDeg={lonDeg}
            latDeg={latDeg}
            scaleMode={scaleMode}
          />
          <EnsembleInstancedPoints
            points={activePoints}
            rMedianAu={cmeRadius.p50}
            scaleMode={scaleMode}
            reducedMotion={reducedMotion}
          />
        </>
      )}

      <Twin3DCallouts
        earthPos={earthPos}
        marsPos={marsPos}
        bodiesState={bodiesState}
        cmes={cmes}
        clock={clock}
        ensemble={activeEnsemble}
      />

      <PostEffects quality={quality} />
      <OrbitControls enableDamping dampingFactor={0.07} maxPolarAngle={Math.PI / 2.05} />
    </Canvas>
  );
}
