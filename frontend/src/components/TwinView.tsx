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

function Starfield({ count = 1200 }: { count?: number }) {
  const ref = useRef<THREE.Points>(null);
  const { positions, colors } = useMemo(() => {
    const pos = new Float32Array(count * 3);
    const col = new Float32Array(count * 3);
    const palette = [
      new THREE.Color("#e0f2fe"),
      new THREE.Color("#fde68a"),
      new THREE.Color("#ddd6fe"),
      new THREE.Color("#bae6fd"),
    ];
    let seed = 1337;
    const next = () => {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      return seed / 0xffffffff;
    };
    for (let i = 0; i < count; i += 1) {
      const r = 42 + next() * 38;
      const theta = next() * Math.PI * 2;
      const phi = Math.acos(2 * next() - 1);
      pos[i * 3] = r * Math.sin(phi) * Math.cos(theta);
      pos[i * 3 + 1] = r * Math.cos(phi);
      pos[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta);
      const c = palette[i % palette.length];
      col[i * 3] = c.r;
      col[i * 3 + 1] = c.g;
      col[i * 3 + 2] = c.b;
    }
    return { positions: pos, colors: col };
  }, [count]);

  useFrame((_, delta) => {
    if (ref.current) {
      ref.current.rotation.y += delta * 0.005;
    }
  });

  return (
    <points ref={ref}>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" count={count} array={positions} itemSize={3} />
        <bufferAttribute attach="attributes-color" count={count} array={colors} itemSize={3} />
      </bufferGeometry>
      <pointsMaterial size={0.16} vertexColors transparent opacity={0.8} sizeAttenuation />
    </points>
  );
}

function HolographicTableDeck() {
  return (
    <group position={[0, -1.65, 0]}>
      {/* Dark glass table surface */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
        <circleGeometry args={[12.5, 72]} />
        <meshStandardMaterial color="#060d1a" metalness={0.65} roughness={0.35} transparent opacity={0.86} />
      </mesh>
      {/* Metallic outer table bezel */}
      <mesh rotation={[Math.PI / 2, 0, 0]}>
        <torusGeometry args={[12.5, 0.24, 16, 80]} />
        <meshStandardMaterial color="#1e293b" metalness={0.8} roughness={0.25} />
      </mesh>
      {/* Glowing cyan inner rim */}
      <mesh rotation={[Math.PI / 2, 0, 0]} position={[0, 0.04, 0]}>
        <torusGeometry args={[12.2, 0.035, 10, 80]} />
        <meshBasicMaterial color="#38bdf8" transparent opacity={0.55} />
      </mesh>
      {/* Holographic polar & Cartesian grids */}
      <polarGridHelper args={[12.0, 12, 6, 72, "#1e3a5f", "#0ea5e9"]} position={[0, 0.02, 0]} />
      <gridHelper args={[16, 16, "#1e293b", "#0f172a"]} position={[0, 0.01, 0]} />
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
    if (coronaRef.current) {
      coronaRef.current.scale.setScalar(1 + Math.sin(t * 2.2) * 0.06);
    }
    if (outerFlareRef.current) {
      outerFlareRef.current.scale.setScalar(1 + Math.cos(t * 1.5) * 0.08);
    }
    if (coreRef.current) {
      coreRef.current.rotation.y = t * 0.14;
    }
    if (holoRingRef.current) {
      holoRingRef.current.rotation.z = -t * 0.25;
    }
  });

  return (
    <group position={[0, 0, 0]}>
      <mesh ref={coreRef}>
        <sphereGeometry args={[0.72, 36, 36]} />
        <meshStandardMaterial
          map={sunTex ?? undefined}
          color="#fde047"
          emissive="#ff7b00"
          emissiveMap={sunTex ?? undefined}
          emissiveIntensity={1.2}
        />
        <Html position={[0.65, 0.85, 0]} center style={calloutStyle("#fef3c7", "rgba(251,146,60,0.6)")}>
          <div style={{ fontWeight: 800 }}>SOL · THE SUN</div>
          <div style={{ fontSize: 9, color: "#fed7aa" }}>ACTIVE TELEMETRY</div>
        </Html>
      </mesh>
      <mesh ref={coronaRef}>
        <sphereGeometry args={[1.04, 28, 28]} />
        <meshBasicMaterial color="#fb923c" transparent opacity={0.2} depthWrite={false} />
      </mesh>
      <mesh ref={outerFlareRef}>
        <sphereGeometry args={[1.42, 24, 24]} />
        <meshBasicMaterial color="#f59e0b" transparent opacity={0.08} depthWrite={false} />
      </mesh>
      <mesh ref={holoRingRef} rotation={[Math.PI / 2.2, 0, 0]}>
        <torusGeometry args={[1.55, 0.015, 8, 64]} />
        <meshBasicMaterial color="#fbbf24" transparent opacity={0.45} />
      </mesh>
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
  const cage1Ref = useRef<THREE.Mesh>(null);
  const cage2Ref = useRef<THREE.Mesh>(null);
  const earthTex = useMemo(() => createEarthTexture(), []);

  useFrame(({ clock }) => {
    const t = clock.getElapsedTime();
    if (planetRef.current) planetRef.current.rotation.y = t * 0.35;
    if (cage1Ref.current) cage1Ref.current.rotation.y = -t * 0.3;
    if (cage2Ref.current) cage2Ref.current.rotation.x = t * 0.25;
  });

  return (
    <group>
      <group position={position}>
        <mesh ref={planetRef}>
          <sphereGeometry args={[0.36, 32, 32]} />
          <meshStandardMaterial
            map={earthTex ?? undefined}
            color={earthTex ? "#ffffff" : "#0284c7"}
            roughness={0.55}
            metalness={0.1}
          />
          <Html position={[0, 0.78, 0]} center style={calloutStyle("#bae6fd", "rgba(56,189,248,0.55)")}>
            <div style={{ fontWeight: 800 }}>EARTH</div>
            <div style={{ fontSize: 9, color: "#7dd3fc" }}>TERRA · 1.00 AU · 29.78 km/s</div>
          </Html>
        </mesh>
        {/* Atmospheric glow */}
        <mesh>
          <sphereGeometry args={[0.41, 24, 24]} />
          <meshBasicMaterial color="#38bdf8" transparent opacity={0.22} depthWrite={false} />
        </mesh>
        {/* Holographic magnetosphere orbital rings */}
        <mesh ref={cage1Ref} rotation={[Math.PI / 2.6, 0.2, 0]}>
          <torusGeometry args={[0.62, 0.012, 8, 48]} />
          <meshBasicMaterial color="#38bdf8" transparent opacity={0.55} />
        </mesh>
        <mesh ref={cage2Ref} rotation={[0.4, Math.PI / 3, 0]}>
          <torusGeometry args={[0.56, 0.01, 8, 48]} />
          <meshBasicMaterial color="#7dd3fc" transparent opacity={0.4} />
        </mesh>
      </group>
      {moonPos && (
        <mesh position={moonPos}>
          <sphereGeometry args={[0.085, 14, 14]} />
          <meshStandardMaterial color="#cbd5e1" roughness={0.9} />
        </mesh>
      )}
    </group>
  );
}

function MarsSystem({ position }: { position: [number, number, number] }) {
  const planetRef = useRef<THREE.Mesh>(null);
  const cage1Ref = useRef<THREE.Mesh>(null);
  const cage2Ref = useRef<THREE.Mesh>(null);
  const marsTex = useMemo(() => createMarsTexture(), []);

  useFrame(({ clock }) => {
    const t = clock.getElapsedTime();
    if (planetRef.current) planetRef.current.rotation.y = t * 0.28;
    if (cage1Ref.current) cage1Ref.current.rotation.y = t * 0.25;
    if (cage2Ref.current) cage2Ref.current.rotation.z = -t * 0.2;
  });

  return (
    <group position={position}>
      <mesh ref={planetRef}>
        <sphereGeometry args={[0.3, 32, 32]} />
        <meshStandardMaterial
          map={marsTex ?? undefined}
          color={marsTex ? "#ffffff" : "#e11d48"}
          roughness={0.82}
        />
        <Html position={[0, 0.78, 0]} center style={calloutStyle("#fecdd3", "rgba(251,113,133,0.55)")}>
          <div style={{ fontWeight: 800 }}>MARS</div>
          <div style={{ fontSize: 9, color: "#fda4af" }}>ARES · 1.52 AU · ORBITAL PATH</div>
        </Html>
      </mesh>
      <mesh>
        <sphereGeometry args={[0.34, 24, 24]} />
        <meshBasicMaterial color="#fb7185" transparent opacity={0.18} depthWrite={false} />
      </mesh>
      <mesh ref={cage1Ref} rotation={[Math.PI / 2.4, -0.2, 0]}>
        <torusGeometry args={[0.52, 0.012, 8, 48]} />
        <meshBasicMaterial color="#fb923c" transparent opacity={0.5} />
      </mesh>
      <mesh ref={cage2Ref} rotation={[0.3, Math.PI / 4, 0]}>
        <torusGeometry args={[0.48, 0.01, 8, 48]} />
        <meshBasicMaterial color="#fda4af" transparent opacity={0.38} />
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
      <sphereGeometry args={[0.095, 12, 12]} />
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

  return <Line points={pts} color={color} lineWidth={1.2} transparent opacity={0.5} />;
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
      const rAu = Math.max(0.08, Math.min(2.2, rMedianAu * ratio));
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
        scale: pt.is_hit ? 1.15 : 0.72,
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
    { r: scaleRadiusAu(radiusAu.p95, scaleMode), color: "#fb923c", opacity: 0.22, wireframe: true },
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
      {r50 > 0.1 && (
        <mesh rotation={[0, 0, -Math.PI / 2]}>
          <sphereGeometry args={[r50, 28, 20, 0, Math.PI * 2, 0, halfRad]} />
          <meshBasicMaterial
            color="#fbbf24"
            transparent
            opacity={0.14}
            wireframe
            side={THREE.DoubleSide}
            depthWrite={false}
          />
        </mesh>
      )}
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
    padding: "3px 8px",
    borderRadius: 6,
    background: "rgba(6, 10, 22, 0.85)",
    backdropFilter: "blur(8px)",
    border: `1px solid ${border}`,
    pointerEvents: "none",
    whiteSpace: "nowrap",
    textAlign: "left",
    boxShadow: "0 4px 16px rgba(0,0,0,0.45)",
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
        return [earthPos[0] + (dx / norm) * 0.72, earthPos[1] + (dy / norm) * 0.72, earthPos[2] + (dz / norm) * 0.72];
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
          camera={{ position: [-1.2, 9.8, 17.5], fov: 44 }}
          gl={{ preserveDrawingBuffer: true, antialias: true }}
        >
          <color attach="background" args={["#040712"]} />
          <fog attach="fog" args={["#040712", 26, 70]} />
          <ambientLight intensity={0.5} />
          <pointLight position={[0, 0, 0]} intensity={115} color="#fff7ed" />
          <directionalLight position={[6, 12, 8]} intensity={0.6} color="#bae6fd" />
          <Starfield count={1200} />

          <HolographicTableDeck />

          <EclipticRing radius={scaleRadiusAu(1.0, scaleMode)} color="#0ea5e9" />
          <EclipticRing radius={scaleRadiusAu(1.52, scaleMode)} color="#fb7185" />
          {earthTrail.length > 1 && <Line points={earthTrail} color="#38bdf8" lineWidth={1.6} transparent opacity={0.6} />}
          {marsTrail.length > 1 && <Line points={marsTrail} color="#fb7185" lineWidth={1.6} transparent opacity={0.6} />}

          <PulsingSun />
          <EarthSystem position={earthPos} moonPos={moonPos} />
          <MarsSystem position={marsPos} />

          {/* STEREO-A spacecraft marker */}
          <mesh position={stereoPos}>
            <octahedronGeometry args={[0.13, 0]} />
            <meshBasicMaterial color="#34d399" />
            <Html position={[0, 0.48, 0]} center style={calloutStyle("#6ee7b7", "rgba(52,211,153,0.5)")}>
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
          <OrbitControls enableDamping dampingFactor={0.07} maxPolarAngle={Math.PI / 2.05} />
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
