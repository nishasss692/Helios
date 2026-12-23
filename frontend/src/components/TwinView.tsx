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
      dummy.scale.setScalar(pt.is_hit ? 1.0 : 0.65);
      dummy.updateMatrix();
      mesh.setMatrixAt(idx, dummy.matrix);

      color.set(pt.is_hit ? "#38bdf8" : pt.is_flank ? "#f59e0b" : "#94a3b8");
      mesh.setColorAt(idx, color);
    });
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  }, [points, rMedianAu, scaleMode, dummy, color]);

  if (points.length === 0) return null;
  return (
    <instancedMesh ref={meshRef} args={[undefined, undefined, points.length]}>
      <sphereGeometry args={[0.06, 8, 8]} />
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
    { r: scaleRadiusAu(radiusAu.p50, scaleMode), color: "#38bdf8", opacity: 0.24, wireframe: false },
    { r: scaleRadiusAu(radiusAu.p95, scaleMode), color: "#f59e0b", opacity: 0.14, wireframe: true },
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
      style={{ width: "100%", height: "420px", background: "#070b14", borderRadius: 8, border: "1px solid #1e293b" }}
    >
      <circle cx={s.cx} cy={s.cy} r={scaleRadiusAu(1.0, scaleMode) * 18} fill="none" stroke="#1e293b" strokeDasharray="3 4" />
      <circle cx={s.cx} cy={s.cy} r={scaleRadiusAu(1.52, scaleMode) * 18} fill="none" stroke="#1e293b" strokeDasharray="3 4" />
      {cmeRadius && (
        <>
          <path d={wedgePath(cmeRadius.p95)} fill="rgba(245, 158, 11, 0.12)" stroke="#f59e0b" strokeDasharray="4 3" />
          <path d={wedgePath(cmeRadius.p50)} fill="rgba(56, 189, 248, 0.20)" stroke="#38bdf8" />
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
                fill={pt.is_hit ? "#38bdf8" : "#f59e0b"}
                opacity={0.55}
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
      <circle cx={s.cx} cy={s.cy} r={10} fill="#ffb703" />
      <text x={s.cx + 12} y={s.cy + 4} fill="#fde68a" fontSize={11}>Sun</text>
      <circle cx={e.cx} cy={e.cy} r={6} fill="#38bdf8" />
      <text x={e.cx + 8} y={e.cy + 4} fill="#bae6fd" fontSize={11}>Earth</text>
      <circle cx={m.cx} cy={m.cy} r={5} fill="#fb7185" />
      <text x={m.cx + 8} y={m.cy + 4} fill="#fecdd3" fontSize={11}>Mars</text>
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
  const marsAu = geometryMars.positions_au.mars?.[gIdx] ?? [-1.5, 0, 0];
  const earthPos = scalePositionAu(earthAu, scaleMode);
  const marsPos = scalePositionAu(marsAu, scaleMode);
  const occluded = Boolean(geometryMars.occluded?.[gIdx]);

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
    <section aria-label="Heliocentric Twin">
      <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center", marginBottom: 12 }}>
        <button
          type="button"
          onClick={() => setScaleMode(scaleMode === "compressed" ? "linear" : "compressed")}
          style={btnStyle}
        >
          Distance scale: <strong>{scaleMode}</strong>
        </button>
        <button
          type="button"
          onClick={() => setEnsMode(ensMode === "prior" ? "posterior" : "prior")}
          disabled={!hasPosterior}
          style={btnStyle}
        >
          Ensemble: <strong>{usePosterior ? "Posterior (assimilated)" : "Prior"}</strong>
          {!hasPosterior ? " (no observation at clock)" : ""}
        </button>
        <button type="button" onClick={() => setForce2D(!force2D)} style={btnStyle}>
          Renderer: <strong>{show3D ? "3D WebGL" : "2D SVG"}</strong>
        </button>
        <span
          style={{
            padding: "4px 10px",
            borderRadius: 6,
            background: occluded ? "rgba(100,116,139,0.25)" : riskVis.bg,
            border: `1px solid ${occluded ? "#64748b" : riskVis.color}`,
            color: occluded ? "#cbd5e1" : riskVis.color,
            fontSize: 13,
          }}
        >
          {occluded
            ? "■ LINK OCCLUDED (Sun line-of-sight blocked)"
            : `${riskVis.icon} Earth-Mars Link: ${riskVis.label} (R=${marsRisk.toFixed(3)})`}
        </span>
      </div>

      {show3D ? (
        <div style={{ height: 420, borderRadius: 8, overflow: "hidden", border: "1px solid #1e293b", background: "#05070d" }}>
          <Canvas camera={{ position: [0, 9, 13], fov: 48 }} gl={{ preserveDrawingBuffer: true, antialias: true }}>
            <ambientLight intensity={0.55} />
            <pointLight position={[0, 0, 0]} intensity={80} />
            <mesh position={[0, 0, 0]}>
              <sphereGeometry args={[0.55, 24, 24]} />
              <meshStandardMaterial color="#ffb703" emissive="#ffb703" emissiveIntensity={0.6} />
            </mesh>
            <mesh position={earthPos}>
              <sphereGeometry args={[0.28, 24, 24]} />
              <meshStandardMaterial color="#38bdf8" emissive="#0284c7" emissiveIntensity={0.3} />
              <Html position={[0, 0.55, 0]} center style={{ color: "#bae6fd", fontSize: 11, pointerEvents: "none" }}>
                Earth
              </Html>
            </mesh>
            <mesh position={marsPos}>
              <sphereGeometry args={[0.22, 24, 24]} />
              <meshStandardMaterial color="#fb7185" emissive="#e11d48" emissiveIntensity={0.3} />
              <Html position={[0, 0.5, 0]} center style={{ color: "#fecdd3", fontSize: 11, pointerEvents: "none" }}>
                Mars
              </Html>
            </mesh>
            <Line
              points={[earthPos, marsPos]}
              color={occluded ? "#64748b" : riskVis.color}
              lineWidth={2}
              dashed={occluded}
              dashSize={0.3}
              gapSize={0.25}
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
            <OrbitControls />
          </Canvas>
        </div>
      ) : (
        <TwinSvgFallback
          sunPos={[0, 0, 0]}
          earthPos={earthPos}
          marsPos={marsPos}
          linkColor={riskVis.color}
          occluded={occluded}
          cmeRadius={cmeRadius}
          halfAngleDeg={halfAngleDeg}
          lonDeg={lonDeg}
          scaleMode={scaleMode}
          points={activePoints}
        />
      )}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: 10, marginTop: 12 }}>
        <div style={cardStyle}>
          <div style={mutedLabel}>Active Ensemble</div>
          <div><strong>{activeEns.ensemble_id}</strong> ({usePosterior ? "Posterior" : "Prior"})</div>
          <div>Hit prob: {(activeEns.hit_prob * 100).toFixed(1)}% · ESS: {activeEns.ess ? activeEns.ess.toFixed(1) : "n/a (prior)"}</div>
        </div>
        <div style={cardStyle}>
          <div style={mutedLabel}>CME Front Radius @ {formatUtc(clock)}</div>
          <div>p05 / p50 / p95 (AU): {cmeRadius ? `${cmeRadius.p05.toFixed(2)} / ${cmeRadius.p50.toFixed(2)} / ${cmeRadius.p95.toFixed(2)}` : "n/a"}</div>
          <div>Dir lon={lonDeg}°, lat={latDeg}°, half-angle={halfAngleDeg}°</div>
        </div>
        <div style={cardStyle}>
          <div style={mutedLabel}>Arrival Quantiles (Earth)</div>
          <div>p05: {formatUtc(activeEns.quantiles_arrival.p05)}</div>
          <div>p50: {formatUtc(activeEns.quantiles_arrival.p50)}</div>
          <div>p95: {formatUtc(activeEns.quantiles_arrival.p95)}</div>
        </div>
      </div>
    </section>
  );
}

const btnStyle: React.CSSProperties = {
  background: "#0f172a",
  color: "#e2e8f0",
  border: "1px solid #334155",
  borderRadius: 6,
  padding: "6px 12px",
  cursor: "pointer",
  fontSize: 13,
};

const cardStyle: React.CSSProperties = {
  background: "#0f172a",
  border: "1px solid #1e293b",
  borderRadius: 8,
  padding: 12,
  fontSize: 13,
};

const mutedLabel: React.CSSProperties = {
  color: "#94a3b8",
  fontSize: 11,
  textTransform: "uppercase",
  marginBottom: 4,
};
