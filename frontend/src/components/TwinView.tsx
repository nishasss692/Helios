import { Html, Line, OrbitControls } from "@react-three/drei";
import { Canvas } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import {
  detectWebGLSupport,
  findNearestIndex,
  formatUtc,
  interpolatedRadiusAu,
  riskColorAndLabel,
  scalePositionAu,
  scaleRadiusAu,
  type DistanceScaleMode,
} from "../lib/helpers";
import type {
  EnsemblePoint,
  EnsembleSummary,
  EnsembleTrack,
  GeometrySeries,
  RiskSeries,
} from "../types";

interface TwinViewProps {
  clock: string;
  geometryEarth: GeometrySeries;
  geometryMars: GeometrySeries;
  priorEnsemble: EnsembleSummary;
  posteriorEnsemble: EnsembleSummary;
  priorTrack: EnsembleTrack;
  posteriorTrack: EnsembleTrack;
  priorPoints: EnsemblePoint[];
  posteriorPoints: EnsemblePoint[];
  riskMars: RiskSeries;
  hasPosterior: boolean;
}

function Starfield({ count = 900 }: { count?: number }) {
  const positions = useMemo(() => {
    const arr = new Float32Array(count * 3);
    // Deterministic LCG PRNG so tests and screenshots are 100% reproducible
    let seed = 1337;
    const next = () => {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      return seed / 0xffffffff;
    };
    for (let i = 0; i < count; i += 1) {
      const r = 38 + next() * 32;
      const theta = next() * Math.PI * 2;
      const phi = Math.acos(2 * next() - 1);
      arr[i * 3] = r * Math.sin(phi) * Math.cos(theta);
      arr[i * 3 + 1] = r * Math.cos(phi);
      arr[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta);
    }
    return arr;
  }, [count]);

  return (
    <points>
      <bufferGeometry>
        <bufferAttribute
          attach="attributes-position"
          count={count}
          array={positions}
          itemSize={3}
        />
      </bufferGeometry>
      <pointsMaterial size={0.14} color="#cbd5e1" transparent opacity={0.75} sizeAttenuation />
    </points>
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

  return <Line points={pts} color={color} lineWidth={1} transparent opacity={0.55} />;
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

  useEffect(() => {
    const mesh = meshRef.current;
    if (!mesh || points.length === 0) return;
    const medianArrH =
      points.reduce((acc, p) => acc + p.arrival_hours, 0) / Math.max(points.length, 1);

    points.forEach((pt, idx) => {
      const ratio = medianArrH > 0 ? medianArrH / Math.max(pt.arrival_hours, 1) : 1;
      const rAu = Math.max(0.08, Math.min(2.2, rMedianAu * ratio));
      const rScene = scaleRadiusAu(rAu, scaleMode);
      const lonRad = (pt.cme_lon_deg * Math.PI) / 180;
      const latRad = (pt.cme_lat_deg * Math.PI) / 180;
      const spreadTheta = ((idx % 17) - 8) * (pt.half_angle_deg / 18) * (Math.PI / 180);
      const spreadPhi = (((idx * 7) % 13) - 6) * (pt.half_angle_deg / 22) * (Math.PI / 180);
      const theta = lonRad + spreadTheta;
      const phi = latRad + spreadPhi;

      const x = rScene * Math.cos(phi) * Math.cos(theta);
      const y = rScene * Math.sin(phi);
      const z = -rScene * Math.cos(phi) * Math.sin(theta);

      dummy.position.set(x, y, z);
      dummy.scale.setScalar(pt.is_hit ? 1.15 : 0.72);
      dummy.updateMatrix();
      mesh.setMatrixAt(idx, dummy.matrix);

      color.set(pt.is_hit ? "#38bdf8" : pt.is_flank ? "#fbbf24" : "#94a3b8");
      mesh.setColorAt(idx, color);
    });
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  }, [points, rMedianAu, scaleMode, dummy, color]);

  if (points.length === 0) return null;
  return (
    <instancedMesh ref={meshRef} args={[undefined, undefined, points.length]}>
      <sphereGeometry args={[0.055, 8, 8]} />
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

  const shells = [
    { r: scaleRadiusAu(radiusAu.p05, scaleMode), color: "#93c5fd", opacity: 0.14, wireframe: true },
    { r: scaleRadiusAu(radiusAu.p50, scaleMode), color: "#38bdf8", opacity: 0.22, wireframe: false },
    { r: scaleRadiusAu(radiusAu.p95, scaleMode), color: "#f59e0b", opacity: 0.16, wireframe: true },
  ];

  // Spherical shock cap at p50 front
  const r50 = scaleRadiusAu(radiusAu.p50, scaleMode);

  return (
    <group rotation={[0, lonRad, latRad]}>
      {shells.map((s, i) => {
        if (s.r <= 0.05) return null;
        const coneRadius = s.r * Math.tan(halfRad);
        return (
          <mesh key={i} position={[s.r / 2, 0, 0]} rotation={[0, 0, Math.PI / 2]}>
            <coneGeometry args={[coneRadius, s.r, 32, 1, true]} />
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
            color="#7dd3fc"
            transparent
            opacity={0.18}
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
    cx: 260 + p[0] * 18,
    cy: 190 + p[2] * 18,
  });
  const s = toSvg(sunPos);
  const e = toSvg(earthPos);
  const m = toSvg(marsPos);

  const trailPoints = (trail: [number, number, number][]) =>
    trail.map((p) => {
      const pt = toSvg(p);
      return `${pt.cx.toFixed(1)},${pt.cy.toFixed(1)}`;
    }).join(" ");

  const wedgePath = (rAu: number) => {
    const rPx = scaleRadiusAu(rAu, scaleMode) * 18;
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
      viewBox="0 0 520 380"
      aria-label="2D heliocentric fallback twin view"
      style={{ width: "100%", height: "440px", background: "#050811", borderRadius: 8, border: "1px solid #1e293b" }}
    >
      <defs>
        <radialGradient id="sunGlow" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#fef08a" stopOpacity="1" />
          <stop offset="45%" stopColor="#ffb703" stopOpacity="0.9" />
          <stop offset="100%" stopColor="#f59e0b" stopOpacity="0" />
        </radialGradient>
      </defs>
      {/* Range rings */}
      {[0.5, 1.0, 1.52].map((au) => {
        const r = scaleRadiusAu(au, scaleMode) * 18;
        return (
          <g key={au}>
            <circle cx={s.cx} cy={s.cy} r={r} fill="none" stroke="#1e293b" strokeDasharray="3 4" />
            <text x={s.cx + r + 3} y={s.cy - 3} fill="#475569" fontSize={9}>
              {au} AU
            </text>
          </g>
        );
      })}
      {/* Ephemeris trails */}
      {earthTrail.length > 1 && (
        <polyline points={trailPoints(earthTrail)} fill="none" stroke="#0ea5e9" strokeWidth={1.2} strokeOpacity={0.45} />
      )}
      {marsTrail.length > 1 && (
        <polyline points={trailPoints(marsTrail)} fill="none" stroke="#fb7185" strokeWidth={1.2} strokeOpacity={0.45} />
      )}
      {/* CME cones + ensemble points */}
      {cmeRadius && (
        <>
          <path d={wedgePath(cmeRadius.p95)} fill="rgba(245, 158, 11, 0.12)" stroke="#f59e0b" strokeDasharray="4 3" />
          <path d={wedgePath(cmeRadius.p50)} fill="rgba(56, 189, 248, 0.22)" stroke="#38bdf8" />
          <path d={wedgePath(cmeRadius.p05)} fill="none" stroke="#93c5fd" strokeDasharray="2 3" />
          {points.map((pt, idx) => {
            const ratio = medianArrH > 0 ? medianArrH / Math.max(pt.arrival_hours, 1) : 1;
            const rAu = Math.max(0.08, Math.min(2.2, cmeRadius.p50 * ratio));
            const rPx = scaleRadiusAu(rAu, scaleMode) * 18;
            const spread = ((idx % 17) - 8) * (pt.half_angle_deg / 18);
            const ang = ((pt.cme_lon_deg + spread) * Math.PI) / 180;
            return (
              <circle
                key={pt.index}
                cx={s.cx + rPx * Math.cos(ang)}
                cy={s.cy - rPx * Math.sin(ang)}
                r={pt.is_hit ? 1.5 : 1.0}
                fill={pt.is_hit ? "#38bdf8" : "#fbbf24"}
                opacity={0.6}
              />
            );
          })}
        </>
      )}
      {/* Earth-Mars link */}
      <line
        x1={e.cx}
        y1={e.cy}
        x2={m.cx}
        y2={m.cy}
        stroke={occluded ? "#64748b" : linkColor}
        strokeWidth={2.5}
        strokeDasharray={occluded ? "6 6" : undefined}
      />
      {/* Sun corona + core */}
      <circle cx={s.cx} cy={s.cy} r={22} fill="url(#sunGlow)" />
      <circle cx={s.cx} cy={s.cy} r={9} fill="#fef08a" />
      <text x={s.cx + 12} y={s.cy + 4} fill="#fde68a" fontSize={11}>Sun</text>
      {/* Earth & Mars */}
      <circle cx={e.cx} cy={e.cy} r={6} fill="#38bdf8" stroke="#bae6fd" strokeWidth={1.2} />
      <text x={e.cx + 9} y={e.cy + 4} fill="#bae6fd" fontSize={11}>Earth</text>
      <circle cx={m.cx} cy={m.cy} r={5} fill="#fb7185" stroke="#fecdd3" strokeWidth={1.1} />
      <text x={m.cx + 9} y={m.cy + 4} fill="#fecdd3" fontSize={11}>Mars</text>
    </svg>
  );
}

export function TwinView({
  clock,
  geometryEarth,
  geometryMars,
  priorEnsemble,
  posteriorEnsemble,
  priorTrack,
  posteriorTrack,
  priorPoints,
  posteriorPoints,
  riskMars,
  hasPosterior,
}: TwinViewProps) {
  const [scaleMode, setScaleMode] = useState<DistanceScaleMode>("compressed");
  const [ensMode, setEnsMode] = useState<"prior" | "posterior">(hasPosterior ? "posterior" : "prior");
  const [force2D, setForce2D] = useState<boolean>(false);
  const [cameraPreset, setCameraPreset] = useState<"perspective" | "top">("perspective");
  const webglAvailable = useMemo(() => detectWebGLSupport(), []);

  useEffect(() => {
    setEnsMode(hasPosterior ? "posterior" : "prior");
  }, [hasPosterior]);

  const usePosterior = ensMode === "posterior" && hasPosterior;
  const activeEns = usePosterior ? posteriorEnsemble : priorEnsemble;
  const activeTrack = usePosterior ? posteriorTrack : priorTrack;
  const activePoints = usePosterior ? posteriorPoints : priorPoints;

  const gIdx = findNearestIndex(geometryEarth.timestamps, clock);
  const earthAu = geometryEarth.positions_au.earth?.[gIdx] ?? [1, 0, 0];
  const moonAu = geometryEarth.positions_au.moon?.[gIdx];
  const marsAu = geometryMars.positions_au.mars?.[gIdx] ?? [-1.5, 0, 0];
  const earthPos = scalePositionAu(earthAu, scaleMode);
  const marsPos = scalePositionAu(marsAu, scaleMode);
  const occluded = Boolean(geometryMars.occluded?.[gIdx]);

  const earthTrail = useMemo(
    () => (geometryEarth.positions_au.earth ?? []).map((p) => scalePositionAu(p, scaleMode)),
    [geometryEarth.positions_au.earth, scaleMode],
  );
  const marsTrail = useMemo(
    () => (geometryMars.positions_au.mars ?? []).map((p) => scalePositionAu(p, scaleMode)),
    [geometryMars.positions_au.mars, scaleMode],
  );

  // Exaggerate Moon offset slightly in display coordinates so it's distinct from Earth
  const moonPos: [number, number, number] | null = moonAu
    ? (() => {
        const rawMoon = scalePositionAu(moonAu, scaleMode);
        const dx = rawMoon[0] - earthPos[0];
        const dy = rawMoon[1] - earthPos[1];
        const dz = rawMoon[2] - earthPos[2];
        const norm = Math.hypot(dx, dy, dz) || 1;
        return [earthPos[0] + (dx / norm) * 0.65, earthPos[1] + (dy / norm) * 0.65, earthPos[2] + (dz / norm) * 0.65];
      })()
    : null;

  const rIdx = findNearestIndex(riskMars.hours, clock);
  const marsRisk = riskMars.r_total[rIdx] ?? 0;
  const sepAngleDeg = geometryMars.sep_angle_deg?.[gIdx];
  const lightTimeMin = geometryMars.light_time_s?.[gIdx] != null ? geometryMars.light_time_s[gIdx] / 60 : null;
  const riskVis = riskColorAndLabel(marsRisk);

  const cmeRadius = useMemo(
    () => interpolatedRadiusAu(activeTrack.track, clock),
    [activeTrack.track, clock],
  );
  const lonDeg = activeTrack.direction.lon_deg ?? 0;
  const latDeg = activeTrack.direction.lat_deg ?? 0;
  const halfAngleDeg = activeTrack.direction.half_angle_deg ?? 35;

  const show3D = webglAvailable && !force2D;
  const camPos: [number, number, number] =
    cameraPreset === "top" ? [0, 19, 0.01] : [0, 10.5, 15.5];

  return (
    <section aria-label="Heliocentric Twin">
      <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center", marginBottom: 12 }}>
        <button
          type="button"
          className="helios-btn"
          onClick={() => setScaleMode(scaleMode === "compressed" ? "linear" : "compressed")}
        >
          Distance scale: <strong>{scaleMode}</strong>
        </button>
        <button
          type="button"
          className="helios-btn"
          onClick={() => setEnsMode(ensMode === "prior" ? "posterior" : "prior")}
          disabled={!hasPosterior}
        >
          Ensemble: <strong>{usePosterior ? "Posterior (assimilated)" : "Prior"}</strong>
          {!hasPosterior ? " (no observation at clock)" : ""}
        </button>
        <button type="button" className="helios-btn" onClick={() => setForce2D(!force2D)}>
          Renderer: <strong>{show3D ? "3D WebGL" : "2D SVG"}</strong>
        </button>
        {show3D && (
          <button
            type="button"
            className="helios-btn"
            onClick={() => setCameraPreset(cameraPreset === "perspective" ? "top" : "perspective")}
          >
            Camera: <strong>{cameraPreset === "perspective" ? "3D Ecliptic" : "Top-Down"}</strong>
          </button>
        )}
        <span
          style={{
            padding: "5px 11px",
            borderRadius: 7,
            background: occluded ? "rgba(100,116,139,0.25)" : riskVis.bg,
            border: `1px solid ${occluded ? "#64748b" : riskVis.color}`,
            color: occluded ? "#cbd5e1" : riskVis.color,
            fontSize: 12.5,
            fontWeight: 600,
          }}
        >
          {occluded
            ? "■ LINK OCCLUDED (Sun line-of-sight blocked)"
            : `${riskVis.icon} Earth-Mars Link: ${riskVis.label} (R=${marsRisk.toFixed(3)})`}
        </span>
      </div>

      {show3D ? (
        <div className="helios-twin-stage">
          <div className="helios-twin-legend">
            <span><span style={{ color: "#fbbf24" }}>●</span> Sun</span>
            <span><span style={{ color: "#38bdf8" }}>●</span> Earth & Moon</span>
            <span><span style={{ color: "#fb7185" }}>●</span> Mars</span>
            <span><span style={{ color: "#7dd3fc" }}>▲</span> CME p05/p50/p95</span>
            <span>• {activePoints.length} Ensemble Members</span>
          </div>
          <Canvas
            key={cameraPreset}
            camera={{ position: camPos, fov: 46 }}
            gl={{ preserveDrawingBuffer: true, antialias: true }}
          >
            <color attach="background" args={["#03060d"]} />
            <ambientLight intensity={0.45} />
            <pointLight position={[0, 0, 0]} intensity={95} color="#fff7ed" />
            <Starfield count={900} />

            {/* Ecliptic reference orbits & spacecraft ephemeris trails */}
            <EclipticRing radius={scaleRadiusAu(1.0, scaleMode)} color="#1e3a5f" />
            <EclipticRing radius={scaleRadiusAu(1.52, scaleMode)} color="#3f1d2e" />
            {earthTrail.length > 1 && <Line points={earthTrail} color="#38bdf8" lineWidth={1.3} transparent opacity={0.5} />}
            {marsTrail.length > 1 && <Line points={marsTrail} color="#fb7185" lineWidth={1.3} transparent opacity={0.5} />}

            {/* Sun with corona halo */}
            <mesh position={[0, 0, 0]}>
              <sphereGeometry args={[0.52, 32, 32]} />
              <meshStandardMaterial color="#fef08a" emissive="#ffb703" emissiveIntensity={1.1} />
            </mesh>
            <mesh position={[0, 0, 0]}>
              <sphereGeometry args={[0.85, 24, 24]} />
              <meshBasicMaterial color="#f59e0b" transparent opacity={0.18} depthWrite={false} />
            </mesh>

            {/* Earth + atmospheric halo + Moon */}
            <mesh position={earthPos}>
              <sphereGeometry args={[0.26, 28, 28]} />
              <meshStandardMaterial color="#0284c7" emissive="#38bdf8" emissiveIntensity={0.35} roughness={0.55} />
              <Html position={[0, 0.55, 0]} center style={{ color: "#bae6fd", fontSize: 11, pointerEvents: "none" }}>
                Earth
              </Html>
            </mesh>
            <mesh position={earthPos}>
              <sphereGeometry args={[0.32, 20, 20]} />
              <meshBasicMaterial color="#38bdf8" transparent opacity={0.2} depthWrite={false} />
            </mesh>
            {moonPos && (
              <mesh position={moonPos}>
                <sphereGeometry args={[0.08, 12, 12]} />
                <meshStandardMaterial color="#cbd5e1" roughness={0.9} />
              </mesh>
            )}

            {/* Mars + dusty halo */}
            <mesh position={marsPos}>
              <sphereGeometry args={[0.22, 28, 28]} />
              <meshStandardMaterial color="#e11d48" emissive="#fb7185" emissiveIntensity={0.25} roughness={0.8} />
              <Html position={[0, 0.72, 0]} center style={{ color: "#fecdd3", fontSize: 11, pointerEvents: "none" }}>
                Mars
              </Html>
            </mesh>
            <mesh position={marsPos}>
              <sphereGeometry args={[0.27, 20, 20]} />
              <meshBasicMaterial color="#fb7185" transparent opacity={0.16} depthWrite={false} />
            </mesh>

            {/* Earth-Mars Communication Link */}
            <Line
              points={[earthPos, marsPos]}
              color={occluded ? "#64748b" : riskVis.color}
              lineWidth={2.2}
              dashed={occluded}
              dashSize={0.3}
              gapSize={0.25}
            />

            {/* CME Uncertainty Cone + Spherical Shock Cap + 500 Instanced Members */}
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
            <OrbitControls enableDamping dampingFactor={0.08} />
          </Canvas>
        </div>
      ) : (
        <TwinSvgFallback
          sunPos={[0, 0, 0]}
          earthPos={earthPos}
          marsPos={marsPos}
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

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12, marginTop: 14 }}>
        <div className="helios-card" style={{ marginBottom: 0 }}>
          <div className="helios-eyebrow">Active Ensemble</div>
          <div><code>{activeEns.ensemble_id}</code> ({usePosterior ? "Posterior" : "Prior"})</div>
          <div style={{ marginTop: 4, color: "#cbd5e1" }}>
            Hit prob: <strong>{(activeEns.hit_prob * 100).toFixed(1)}%</strong> · ESS:{" "}
            <strong>{activeEns.ess ? activeEns.ess.toFixed(1) : "n/a (prior)"}</strong>
          </div>
        </div>
        <div className="helios-card" style={{ marginBottom: 0 }}>
          <div className="helios-eyebrow">CME Front & Geometry @ {formatUtc(clock)}</div>
          <div>
            p05 / p50 / p95 (AU):{" "}
            <strong className="mono">
              {cmeRadius ? `${cmeRadius.p05.toFixed(2)} / ${cmeRadius.p50.toFixed(2)} / ${cmeRadius.p95.toFixed(2)}` : "n/a"}
            </strong>
          </div>
          <div style={{ marginTop: 4, color: "#cbd5e1" }}>
            Dir lon={lonDeg}°, lat={latDeg}°, w/2={halfAngleDeg}°
            {sepAngleDeg != null && ` · SEP=${sepAngleDeg.toFixed(1)}°`}
            {lightTimeMin != null && ` · OWLT=${lightTimeMin.toFixed(1)}m`}
          </div>
        </div>
        <div className="helios-card" style={{ marginBottom: 0 }}>
          <div className="helios-eyebrow">Arrival Quantiles (Earth)</div>
          <div className="mono" style={{ fontSize: 12 }}>p05: {formatUtc(activeEns.quantiles_arrival.p05)}</div>
          <div className="mono" style={{ fontSize: 12 }}>p50: {formatUtc(activeEns.quantiles_arrival.p50)}</div>
          <div className="mono" style={{ fontSize: 12 }}>p95: {formatUtc(activeEns.quantiles_arrival.p95)}</div>
        </div>
      </div>
    </section>
  );
}
