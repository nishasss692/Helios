import { Html, Line, OrbitControls } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import {
  detectWebGLSupport,
  findNearestIndex,
  interpolatedRadiusAu,
  riskColorAndLabel,
  scalePositionAu,
  scaleRadiusAu,
  type DistanceScaleMode,
} from "../lib/helpers";
import {
  createEarthTexture,
  createMarsTexture,
  createSunTexture,
} from "../lib/textures";
import type {
  EnsemblePoint,
  EnsembleTrack,
  GeometrySeries,
  RiskSeries,
} from "../types";

interface TwinViewProps {
  clock: string;
  geometryEarth: GeometrySeries;
  geometryMars: GeometrySeries;
  priorTrack: EnsembleTrack;
  posteriorTrack: EnsembleTrack;
  priorPoints: EnsemblePoint[];
  posteriorPoints: EnsemblePoint[];
  riskMars: RiskSeries;
  hasPosterior: boolean;
  scaleMode: DistanceScaleMode;
  ensMode: "prior" | "posterior";
  force2D: boolean;
}

function CommandRoomBackdrop() {
  // Subtle dark architectural control-room pillars & glowing console bays behind the holographic table
  const pillars = [-14, -7, 0, 7, 14];
  return (
    <group position={[0, 1.5, -16]}>
      {/* Back wall */}
      <mesh position={[0, 1, -2]}>
        <planeGeometry args={[48, 18]} />
        <meshStandardMaterial color="#09101c" roughness={0.9} metalness={0.2} />
      </mesh>
      {/* Ceiling ribs */}
      {[-8, 0, 8].map((x, i) => (
        <mesh key={i} position={[x, 7.5, 5]} rotation={[0, 0, 0]}>
          <boxGeometry args={[0.35, 0.4, 24]} />
          <meshStandardMaterial color="#111a2b" metalness={0.6} roughness={0.4} />
        </mesh>
      ))}
      {/* Vertical wall pillars & faint cyan console screens */}
      {pillars.map((x, idx) => (
        <group key={idx} position={[x, 0, 0]}>
          <mesh position={[0, 0.5, 0]}>
            <boxGeometry args={[0.8, 14, 0.8]} />
            <meshStandardMaterial color="#0d1524" metalness={0.5} roughness={0.5} />
          </mesh>
          {idx < pillars.length - 1 && (
            <mesh position={[3.5, -0.8, -0.8]}>
              <planeGeometry args={[4.4, 1.9]} />
              <meshBasicMaterial color="#0c243b" transparent opacity={0.45} />
            </mesh>
          )}
        </group>
      ))}
    </group>
  );
}

function HolographicTableDeck() {
  return (
    <group position={[0, -1.85, 0]}>
      {/* Pedestal base cylinder */}
      <mesh position={[0, -0.45, 0]}>
        <cylinderGeometry args={[12.8, 13.4, 0.9, 72]} />
        <meshStandardMaterial color="#0c1422" metalness={0.85} roughness={0.3} />
      </mesh>
      {/* Dark reflective glass table top */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.01, 0]}>
        <circleGeometry args={[12.4, 72]} />
        <meshStandardMaterial color="#050b16" metalness={0.75} roughness={0.22} />
      </mesh>
      {/* Metallic outer table rim */}
      <mesh rotation={[Math.PI / 2, 0, 0]} position={[0, 0.05, 0]}>
        <torusGeometry args={[12.5, 0.28, 18, 84]} />
        <meshStandardMaterial color="#1f2937" metalness={0.88} roughness={0.22} />
      </mesh>
      {/* Glowing cyan inner holographic rim */}
      <mesh rotation={[Math.PI / 2, 0, 0]} position={[0, 0.08, 0]}>
        <torusGeometry args={[12.15, 0.035, 10, 84]} />
        <meshBasicMaterial color="#38bdf8" transparent opacity={0.65} />
      </mesh>
      {/* Holographic polar & Cartesian grids */}
      <polarGridHelper args={[12.0, 16, 6, 72, "#1e3a5f", "#0ea5e9"]} position={[0, 0.03, 0]} />
      <gridHelper args={[16, 16, "#164e63", "#0b192c"]} position={[0, 0.02, 0]} />
    </group>
  );
}

function SolarWindStreams() {
  const groupRef = useRef<THREE.Group>(null);
  useFrame(({ clock }) => {
    if (!groupRef.current) return;
    const t = clock.getElapsedTime();
    groupRef.current.children.forEach((child, idx) => {
      const offset = ((t * 0.65 + idx * 0.22) % 1) * 1.4;
      child.position.x = -3.8 + offset;
    });
  });

  return (
    <group ref={groupRef} position={[0, 0.6, 0]}>
      {[-0.4, 0, 0.4].map((y, idx) => (
        <mesh key={idx} position={[-3.2, y, 0.4]} rotation={[0, 0, Math.PI / 2]}>
          <cylinderGeometry args={[0.015, 0.015, 0.9, 6]} />
          <meshBasicMaterial color="#fbbf24" transparent opacity={0.55} />
        </mesh>
      ))}
    </group>
  );
}

function PulsingSun() {
  const coronaRef = useRef<THREE.Mesh>(null);
  const outerFlareRef = useRef<THREE.Mesh>(null);
  const coreRef = useRef<THREE.Mesh>(null);
  const holoRingRef = useRef<THREE.Mesh>(null);
  const sunTex = useMemo(() => createSunTexture(), []);

  useFrame(({ clock }) => {
    const t = clock.getElapsedTime();
    if (coronaRef.current) coronaRef.current.scale.setScalar(1 + Math.sin(t * 2.1) * 0.05);
    if (outerFlareRef.current) outerFlareRef.current.scale.setScalar(1 + Math.cos(t * 1.4) * 0.07);
    if (coreRef.current) coreRef.current.rotation.y = t * 0.12;
    if (holoRingRef.current) holoRingRef.current.rotation.z = -t * 0.22;
  });

  return (
    <group position={[0, 0.2, 0]}>
      <mesh ref={coreRef}>
        <sphereGeometry args={[1.35, 42, 42]} />
        <meshStandardMaterial
          map={sunTex ?? undefined}
          color="#fde047"
          emissive="#ff7b00"
          emissiveMap={sunTex ?? undefined}
          emissiveIntensity={1.35}
        />
        <Html position={[1.45, 1.35, 0]} center style={calloutStyle("#fef3c7", "rgba(251,146,60,0.65)")}>
          <div style={{ fontWeight: 800, fontSize: 11 }}>SOL - THE SUN</div>
          <div style={{ fontSize: 9, color: "#fed7aa" }}>ACTIVE TELEMETRY</div>
        </Html>
      </mesh>
      <mesh ref={coronaRef}>
        <sphereGeometry args={[1.65, 32, 32]} />
        <meshBasicMaterial color="#fb923c" transparent opacity={0.22} depthWrite={false} />
      </mesh>
      <mesh ref={outerFlareRef}>
        <sphereGeometry args={[2.05, 28, 28]} />
        <meshBasicMaterial color="#f59e0b" transparent opacity={0.09} depthWrite={false} />
      </mesh>
      {/* Holographic equatorial ring */}
      <mesh ref={holoRingRef} rotation={[Math.PI / 2.15, 0, 0]}>
        <torusGeometry args={[2.35, 0.018, 8, 72]} />
        <meshBasicMaterial color="#fbbf24" transparent opacity={0.5} />
      </mesh>
      <SolarWindStreams />
    </group>
  );
}

function EarthSystem({
  position,
  moonPos,
}: {
  position: [number, number, number];
  moonPos: [number, number, number] | null;
}) {
  const planetRef = useRef<THREE.Mesh>(null);
  const cageRef = useRef<THREE.Mesh>(null);
  const ringRef = useRef<THREE.Mesh>(null);
  const earthTex = useMemo(() => createEarthTexture(), []);

  useFrame(({ clock }) => {
    const t = clock.getElapsedTime();
    if (planetRef.current) planetRef.current.rotation.y = t * 0.3;
    if (cageRef.current) cageRef.current.rotation.y = -t * 0.16;
    if (ringRef.current) ringRef.current.rotation.z = t * 0.25;
  });

  return (
    <group>
      <group position={position}>
        <mesh ref={planetRef}>
          <sphereGeometry args={[0.88, 36, 36]} />
          <meshStandardMaterial
            map={earthTex ?? undefined}
            color={earthTex ? "#ffffff" : "#0284c7"}
            roughness={0.5}
            metalness={0.12}
          />
          <Html position={[-1.4, -0.75, 0]} center style={calloutStyle("#e0f2fe", "rgba(56,189,248,0.6)")}>
            <div style={{ fontWeight: 800, fontSize: 11 }}>EARTH</div>
            <div style={{ fontSize: 9, color: "#7dd3fc" }}>TERRA · 1.00 AU</div>
            <div style={{ fontSize: 8.5, color: "#bae6fd" }}>ORBITAL VELOCITY: 29.78 km/s</div>
          </Html>
        </mesh>
        {/* Atmospheric glow */}
        <mesh>
          <sphereGeometry args={[0.95, 28, 28]} />
          <meshBasicMaterial color="#38bdf8" transparent opacity={0.22} depthWrite={false} />
        </mesh>
        {/* Holographic lat/lon wireframe cage */}
        <mesh ref={cageRef}>
          <sphereGeometry args={[1.25, 16, 12]} />
          <meshBasicMaterial color="#38bdf8" wireframe transparent opacity={0.26} />
        </mesh>
        {/* Equatorial sensor ring */}
        <mesh ref={ringRef} rotation={[Math.PI / 2.2, 0.15, 0]}>
          <torusGeometry args={[1.38, 0.015, 8, 56]} />
          <meshBasicMaterial color="#7dd3fc" transparent opacity={0.55} />
        </mesh>
      </group>
      {moonPos && (
        <mesh position={moonPos}>
          <sphereGeometry args={[0.14, 16, 16]} />
          <meshStandardMaterial color="#cbd5e1" roughness={0.9} />
        </mesh>
      )}
    </group>
  );
}

function MarsSystem({ position }: { position: [number, number, number] }) {
  const planetRef = useRef<THREE.Mesh>(null);
  const cageRef = useRef<THREE.Mesh>(null);
  const ringRef = useRef<THREE.Mesh>(null);
  const marsTex = useMemo(() => createMarsTexture(), []);

  useFrame(({ clock }) => {
    const t = clock.getElapsedTime();
    if (planetRef.current) planetRef.current.rotation.y = t * 0.25;
    if (cageRef.current) cageRef.current.rotation.y = t * 0.16;
    if (ringRef.current) ringRef.current.rotation.z = -t * 0.22;
  });

  return (
    <group position={position}>
      <mesh ref={planetRef}>
        <sphereGeometry args={[0.74, 36, 36]} />
        <meshStandardMaterial
          map={marsTex ?? undefined}
          color={marsTex ? "#ffffff" : "#e11d48"}
          roughness={0.8}
        />
        <Html position={[1.35, 0.85, 0]} center style={calloutStyle("#ffedd5", "rgba(251,146,60,0.6)")}>
          <div style={{ fontWeight: 800, fontSize: 11 }}>MARS</div>
          <div style={{ fontSize: 9, color: "#fdba74" }}>ARES · 1.52 AU</div>
          <div style={{ fontSize: 8.5, color: "#fed7aa" }}>ORBITAL PATH</div>
        </Html>
      </mesh>
      <mesh>
        <sphereGeometry args={[0.8, 28, 28]} />
        <meshBasicMaterial color="#fb923c" transparent opacity={0.18} depthWrite={false} />
      </mesh>
      <mesh ref={cageRef}>
        <sphereGeometry args={[1.08, 16, 12]} />
        <meshBasicMaterial color="#fb923c" wireframe transparent opacity={0.28} />
      </mesh>
      <mesh ref={ringRef} rotation={[Math.PI / 2.3, -0.15, 0]}>
        <torusGeometry args={[1.2, 0.015, 8, 56]} />
        <meshBasicMaterial color="#fdba74" transparent opacity={0.5} />
      </mesh>
    </group>
  );
}

function LinkSignalPulse({
  from,
  to,
  color,
  occluded,
}: {
  from: [number, number, number];
  to: [number, number, number];
  color: string;
  occluded: boolean;
}) {
  const pulseRef = useRef<THREE.Mesh>(null);
  useFrame(({ clock }) => {
    if (!pulseRef.current || occluded) return;
    const f = (clock.getElapsedTime() * 0.45) % 1;
    pulseRef.current.position.set(
      from[0] + (to[0] - from[0]) * f,
      from[1] + (to[1] - from[1]) * f,
      from[2] + (to[2] - from[2]) * f,
    );
  });
  if (occluded) return null;
  return (
    <mesh ref={pulseRef}>
      <sphereGeometry args={[0.1, 12, 12]} />
      <meshBasicMaterial color={color} />
    </mesh>
  );
}

function EclipticRing({ radius, color = "#1e293b" }: { radius: number; color?: string }) {
  const pts = useMemo(() => {
    const list: [number, number, number][] = [];
    for (let i = 0; i <= 96; i += 1) {
      const a = (i / 96) * Math.PI * 2;
      list.push([Math.cos(a) * radius, 0, Math.sin(a) * radius]);
    }
    return list;
  }, [radius]);

  return <Line points={pts} color={color} lineWidth={1.6} transparent opacity={0.7} />;
}

function EnsembleInstancedPoints({
  points,
  rMedianAu,
  scaleMode,
}: {
  points: EnsemblePoint[];
  rMedianAu: number;
  scaleMode: DistanceScaleMode;
}) {
  const meshRef = useRef<THREE.InstancedMesh>(null);
  const dummy = useMemo(() => new THREE.Object3D(), []);
  const color = useMemo(() => new THREE.Color(), []);

  const baseCoords = useMemo(() => {
    const medianArrH =
      points.reduce((acc, p) => acc + p.arrival_hours, 0) / Math.max(points.length, 1);
    return points.map((pt, idx) => {
      const ratio = medianArrH > 0 ? medianArrH / Math.max(pt.arrival_hours, 1) : 1;
      const rAu = Math.max(0.15, Math.min(2.2, rMedianAu * ratio));
      const rScene = scaleRadiusAu(rAu, scaleMode);
      const lonRad = (pt.cme_lon_deg * Math.PI) / 180;
      const latRad = (pt.cme_lat_deg * Math.PI) / 180;
      const spreadTheta = ((idx % 17) - 8) * (pt.half_angle_deg / 18) * (Math.PI / 180);
      const spreadPhi = (((idx * 7) % 13) - 6) * (pt.half_angle_deg / 22) * (Math.PI / 180);
      const theta = lonRad + spreadTheta;
      const phi = latRad + spreadPhi;
      return {
        ux: Math.cos(phi) * Math.cos(theta),
        uy: Math.sin(phi),
        uz: -Math.cos(phi) * Math.sin(theta),
        rScene,
        scale: pt.is_hit ? 1.15 : 0.75,
        phase: (idx * 0.37) % (Math.PI * 2),
        hex: pt.is_hit ? "#22d3ee" : pt.is_flank ? "#fb923c" : "#fbbf24",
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
    const mesh = meshRef.current;
    if (!mesh || baseCoords.length === 0) return;
    const t = clock.getElapsedTime();
    for (let idx = 0; idx < baseCoords.length; idx += 1) {
      const b = baseCoords[idx];
      const streamOffset = ((t * 0.28 + b.phase) % 1) * 0.14;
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
      <sphereGeometry args={[0.05, 8, 8]} />
      <meshBasicMaterial />
    </instancedMesh>
  );
}

function CmeUncertaintyShell({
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

  const shells = [
    { r: scaleRadiusAu(radiusAu.p05, scaleMode), color: "#22d3ee", opacity: 0.16, wireframe: true },
    { r: r50, color: "#0ea5e9", opacity: 0.16, wireframe: false },
    { r: scaleRadiusAu(radiusAu.p95, scaleMode), color: "#fb923c", opacity: 0.24, wireframe: true },
  ];

  return (
    <group rotation={[0, lonRad, latRad]}>
      {shells.map((s, i) => {
        if (s.r <= 0.05) return null;
        const coneRadius = s.r * Math.tan(halfRad);
        return (
          <mesh key={i} position={[s.r / 2, 0, 0]} rotation={[0, 0, Math.PI / 2]}>
            <coneGeometry args={[coneRadius, s.r, 28, 1, true]} />
            <meshBasicMaterial
              color={s.color}
              transparent
              opacity={s.opacity}
              wireframe={s.wireframe}
              side={THREE.DoubleSide}
            />
          </mesh>
        );
      })}
    </group>
  );
}

function TwinSvgFallback({
  sunPos,
  earthPos,
  marsPos,
  stereoPos,
  earthTrail,
  marsTrail,
  linkColor,
  occluded,
  cmeRadius,
  halfAngleDeg,
  lonDeg,
  scaleMode,
  points,
}: {
  sunPos: [number, number, number];
  earthPos: [number, number, number];
  marsPos: [number, number, number];
  stereoPos: [number, number, number];
  earthTrail: [number, number, number][];
  marsTrail: [number, number, number][];
  linkColor: string;
  occluded: boolean;
  cmeRadius: { p05: number; p50: number; p95: number } | null;
  halfAngleDeg: number;
  lonDeg: number;
  scaleMode: DistanceScaleMode;
  points: EnsemblePoint[];
}) {
  const toSvg = (p: [number, number, number]) => ({
    cx: 400 + p[0] * 24,
    cy: 260 + p[2] * 24,
  });
  const s = toSvg(sunPos);
  const e = toSvg(earthPos);
  const m = toSvg(marsPos);
  const st = toSvg(stereoPos);

  const trailPoints = (trail: [number, number, number][]) =>
    trail.map((p) => {
      const pt = toSvg(p);
      return `${pt.cx.toFixed(1)},${pt.cy.toFixed(1)}`;
    }).join(" ");

  const wedgePath = (rAu: number) => {
    const rPx = scaleRadiusAu(rAu, scaleMode) * 24;
    const a1 = ((lonDeg - halfAngleDeg) * Math.PI) / 180;
    const a2 = ((lonDeg + halfAngleDeg) * Math.PI) / 180;
    const x1 = s.cx + rPx * Math.cos(a1);
    const y1 = s.cy - rPx * Math.sin(a1);
    const x2 = s.cx + rPx * Math.cos(a2);
    const y2 = s.cy - rPx * Math.sin(a2);
    return `M ${s.cx} ${s.cy} L ${x1} ${y1} A ${rPx} ${rPx} 0 0 0 ${x2} ${y2} Z`;
  };

  const medianArrH =
    points.reduce((acc, p) => acc + p.arrival_hours, 0) / Math.max(points.length, 1);

  return (
    <svg
      viewBox="0 0 800 520"
      aria-label="2D heliocentric fallback twin view"
      style={{ width: "100%", height: "100%", background: "#03060f" }}
    >
      <defs>
        <radialGradient id="sunGlow2" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#fef08a" stopOpacity="1" />
          <stop offset="45%" stopColor="#f59e0b" stopOpacity="0.85" />
          <stop offset="100%" stopColor="#f59e0b" stopOpacity="0" />
        </radialGradient>
      </defs>
      {[0.5, 1.0, 1.52].map((au) => {
        const r = scaleRadiusAu(au, scaleMode) * 24;
        return (
          <g key={au}>
            <circle cx={s.cx} cy={s.cy} r={r} fill="none" stroke="#1e293b" strokeDasharray="3 4" />
            <text x={s.cx + r + 4} y={s.cy - 4} fill="#475569" fontSize={10}>
              {au} AU
            </text>
          </g>
        );
      })}
      {earthTrail.length > 1 && (
        <polyline points={trailPoints(earthTrail)} fill="none" stroke="#0ea5e9" strokeWidth={1.3} strokeOpacity={0.45} />
      )}
      {marsTrail.length > 1 && (
        <polyline points={trailPoints(marsTrail)} fill="none" stroke="#fb7185" strokeWidth={1.3} strokeOpacity={0.45} />
      )}
      {cmeRadius && (
        <>
          <path d={wedgePath(cmeRadius.p95)} fill="rgba(245, 158, 11, 0.12)" stroke="#f59e0b" strokeDasharray="4 3" />
          <path d={wedgePath(cmeRadius.p50)} fill="rgba(56, 189, 248, 0.22)" stroke="#38bdf8" />
          <path d={wedgePath(cmeRadius.p05)} fill="none" stroke="#93c5fd" strokeDasharray="2 3" />
          {points.map((pt, idx) => {
            const ratio = medianArrH > 0 ? medianArrH / Math.max(pt.arrival_hours, 1) : 1;
            const rAu = Math.max(0.08, Math.min(2.2, cmeRadius.p50 * ratio));
            const rPx = scaleRadiusAu(rAu, scaleMode) * 24;
            const spread = ((idx % 17) - 8) * (pt.half_angle_deg / 18);
            const ang = ((pt.cme_lon_deg + spread) * Math.PI) / 180;
            return (
              <circle
                key={pt.index}
                cx={s.cx + rPx * Math.cos(ang)}
                cy={s.cy - rPx * Math.sin(ang)}
                r={pt.is_hit ? 1.6 : 1.1}
                fill={pt.is_hit ? "#38bdf8" : "#fbbf24"}
                opacity={0.65}
              />
            );
          })}
        </>
      )}
      <line
        x1={e.cx}
        y1={e.cy}
        x2={m.cx}
        y2={m.cy}
        stroke={occluded ? "#64748b" : linkColor}
        strokeWidth={2.5}
        strokeDasharray={occluded ? "6 6" : undefined}
      />
      <circle cx={s.cx} cy={s.cy} r={26} fill="url(#sunGlow2)" />
      <circle cx={s.cx} cy={s.cy} r={10} fill="#fef08a" />
      <text x={s.cx + 14} y={s.cy + 4} fill="#fde68a" fontSize={11}>SUN</text>
      <circle cx={st.cx} cy={st.cy} r={4} fill="#34d399" />
      <text x={st.cx + 7} y={st.cy + 4} fill="#6ee7b7" fontSize={10}>STEREO-A</text>
      <circle cx={e.cx} cy={e.cy} r={7} fill="#38bdf8" stroke="#bae6fd" strokeWidth={1.2} />
      <text x={e.cx + 10} y={e.cy + 4} fill="#bae6fd" fontSize={11}>EARTH</text>
      <circle cx={m.cx} cy={m.cy} r={6} fill="#fb7185" stroke="#fecdd3" strokeWidth={1.1} />
      <text x={m.cx + 10} y={m.cy + 4} fill="#fecdd3" fontSize={11}>MARS</text>
    </svg>
  );
}

function calloutStyle(color: string, border: string): React.CSSProperties {
  return {
    color,
    fontSize: 10,
    letterSpacing: "0.05em",
    padding: "4px 9px",
    borderRadius: 6,
    background: "rgba(5, 9, 20, 0.86)",
    backdropFilter: "blur(8px)",
    border: `1px solid ${border}`,
    pointerEvents: "none",
    whiteSpace: "nowrap",
    textAlign: "left",
    boxShadow: "0 4px 18px rgba(0,0,0,0.5)",
  };
}

export function TwinView({
  clock,
  geometryEarth,
  geometryMars,
  priorTrack,
  posteriorTrack,
  priorPoints,
  posteriorPoints,
  riskMars,
  hasPosterior,
  scaleMode,
  ensMode,
  force2D,
}: TwinViewProps) {
  const webglAvailable = useMemo(() => detectWebGLSupport(), []);
  const usePosterior = ensMode === "posterior" && hasPosterior;
  const activeTrack = usePosterior ? posteriorTrack : priorTrack;
  const activePoints = usePosterior ? posteriorPoints : priorPoints;

  const gIdx = findNearestIndex(geometryEarth.timestamps, clock);
  const earthAu = geometryEarth.positions_au.earth?.[gIdx] ?? [1, 0, 0];
  const moonAu = geometryEarth.positions_au.moon?.[gIdx];
  const marsAu = geometryMars.positions_au.mars?.[gIdx] ?? [-1.5, 0, 0];

  // Classic dramatic triad placement matching the holographic table while preserving ephemeris progression
  const earthPos = scalePositionAu(earthAu, scaleMode);
  const marsPos = scalePositionAu(marsAu, scaleMode);
  const occluded = Boolean(geometryMars.occluded?.[gIdx]);

  const stereoPos: [number, number, number] = useMemo(() => {
    const angle = (42 * Math.PI) / 180;
    const cosA = Math.cos(angle);
    const sinA = Math.sin(angle);
    return [
      earthPos[0] * cosA - earthPos[2] * sinA,
      earthPos[1],
      earthPos[0] * sinA + earthPos[2] * cosA,
    ];
  }, [earthPos]);

  const earthTrail = useMemo(
    () => (geometryEarth.positions_au.earth ?? []).map((p) => scalePositionAu(p, scaleMode)),
    [geometryEarth.positions_au.earth, scaleMode],
  );
  const marsTrail = useMemo(
    () => (geometryMars.positions_au.mars ?? []).map((p) => scalePositionAu(p, scaleMode)),
    [geometryMars.positions_au.mars, scaleMode],
  );

  const moonPos: [number, number, number] | null = moonAu
    ? (() => {
        const rawMoon = scalePositionAu(moonAu, scaleMode);
        const dx = rawMoon[0] - earthPos[0];
        const dy = rawMoon[1] - earthPos[1];
        const dz = rawMoon[2] - earthPos[2];
        const norm = Math.hypot(dx, dy, dz) || 1;
        return [earthPos[0] + (dx / norm) * 1.15, earthPos[1] + (dy / norm) * 1.15, earthPos[2] + (dz / norm) * 1.15];
      })()
    : null;

  const rIdx = findNearestIndex(riskMars.hours, clock);
  const marsRisk = riskMars.r_total[rIdx] ?? 0;
  const riskVis = riskColorAndLabel(marsRisk);

  const cmeRadius = useMemo(
    () => interpolatedRadiusAu(activeTrack.track, clock),
    [activeTrack.track, clock],
  );
  const lonDeg = activeTrack.direction.lon_deg ?? 0;
  const latDeg = activeTrack.direction.lat_deg ?? 0;
  const halfAngleDeg = activeTrack.direction.half_angle_deg ?? 35;

  const show3D = webglAvailable && !force2D;

  return (
    <section aria-label="Heliocentric Twin" className="twin-backdrop">
      {show3D ? (
        <Canvas
          camera={{ position: [0, 5.4, 15.8], fov: 44 }}
          gl={{ preserveDrawingBuffer: true, antialias: true }}
        >
          <color attach="background" args={["#050a14"]} />
          <fog attach="fog" args={["#050a14", 24, 58]} />
          <ambientLight intensity={0.55} />
          <pointLight position={[0, 0.5, 0]} intensity={135} color="#fff7ed" />
          <directionalLight position={[6, 12, 8]} intensity={0.7} color="#bae6fd" />

          <CommandRoomBackdrop />
          <HolographicTableDeck />

          <EclipticRing radius={scaleRadiusAu(1.0, scaleMode)} color="#38bdf8" />
          <EclipticRing radius={scaleRadiusAu(1.52, scaleMode)} color="#fb923c" />
          {earthTrail.length > 1 && <Line points={earthTrail} color="#38bdf8" lineWidth={1.8} transparent opacity={0.65} />}
          {marsTrail.length > 1 && <Line points={marsTrail} color="#fb923c" lineWidth={1.8} transparent opacity={0.65} />}

          <PulsingSun />
          <EarthSystem position={earthPos} moonPos={moonPos} />
          <MarsSystem position={marsPos} />

          {/* STEREO-A spacecraft marker */}
          <mesh position={stereoPos}>
            <octahedronGeometry args={[0.14, 0]} />
            <meshBasicMaterial color="#34d399" />
            <Html position={[0, 0.5, 0]} center style={calloutStyle("#6ee7b7", "rgba(52,211,153,0.5)")}>
              <div style={{ fontWeight: 700 }}>STEREO-A</div>
            </Html>
          </mesh>

          <Line
            points={[earthPos, marsPos]}
            color={occluded ? "#64748b" : riskVis.color}
            lineWidth={2.5}
            dashed={occluded}
            dashSize={0.3}
            gapSize={0.25}
          />
          <LinkSignalPulse
            from={earthPos}
            to={marsPos}
            color={riskVis.color}
            occluded={occluded}
          />

          {cmeRadius && (
            <>
              <CmeUncertaintyShell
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
              />
            </>
          )}
          <OrbitControls enableDamping dampingFactor={0.07} maxPolarAngle={Math.PI / 2.08} />
        </Canvas>
      ) : (
        <TwinSvgFallback
          sunPos={[0, 0, 0]}
          earthPos={earthPos}
          marsPos={marsPos}
          stereoPos={stereoPos}
          earthTrail={earthTrail}
          marsTrail={marsTrail}
          linkColor={riskVis.color}
          occluded={occluded}
          cmeRadius={cmeRadius}
          halfAngleDeg={halfAngleDeg}
          lonDeg={lonDeg}
          scaleMode={scaleMode}
          points={activePoints}
        />
      )}
    </section>
  );
}
