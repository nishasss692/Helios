import { Suspense, lazy, useMemo, useState } from "react";
import {
  detectWebGLSupport,
  findNearestIndex,
  interpolatedRadiusAu,
  prefersReducedMotion,
  riskColorAndLabel,
  scalePositionAu,
  scaleRadiusAu,
  selectQualityTier,
  type DistanceScaleMode,
  type QualityTier,
} from "../lib/helpers";
import type {
  BodiesStatePayload,
  CmeItem,
  EnsemblePoint,
  EnsembleSummary,
  EnsembleTrack,
  GeometrySeries,
  RiskSeries,
} from "../types";
import type { CameraPreset } from "./twin/TwinCanvasScene";
import { TwinTelemetryPanels } from "./twin/TwinHudOverlay";

const LazyTwinCanvasScene = lazy(() => import("./twin/TwinCanvasScene"));

interface TwinViewProps {
  clock: string;
  geometryEarth: GeometrySeries;
  geometryMars: GeometrySeries;
  geometryOrbits?: { earth: GeometrySeries; mars: GeometrySeries };
  bodiesState?: BodiesStatePayload;
  cmes: CmeItem[];
  obsMode: string;
  priorEnsemble: EnsembleSummary;
  posteriorEnsemble: EnsembleSummary;
  priorTrack: EnsembleTrack;
  posteriorTrack: EnsembleTrack;
  priorPoints: EnsemblePoint[];
  posteriorPoints: EnsemblePoint[];
  riskMars: RiskSeries;
  hasPosterior: boolean;
  scaleMode: DistanceScaleMode;
  ensMode: "prior" | "posterior";
  force2D: boolean;
  trueScale: boolean;
  onToggleTrueScale: () => void;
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
    trail
      .map((p) => {
        const pt = toSvg(p);
        return `${pt.cx.toFixed(1)},${pt.cy.toFixed(1)}`;
      })
      .join(" ");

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
        <polyline points={trailPoints(earthTrail)} fill="none" stroke="#4cc9f0" strokeWidth={1.3} strokeOpacity={0.5} />
      )}
      {marsTrail.length > 1 && (
        <polyline points={trailPoints(marsTrail)} fill="none" stroke="#fb923c" strokeWidth={1.3} strokeOpacity={0.5} />
      )}
      {cmeRadius && (
        <>
          <path d={wedgePath(cmeRadius.p95)} fill="rgba(245, 158, 11, 0.12)" stroke="#fb923c" strokeDasharray="4 3" />
          <path d={wedgePath(cmeRadius.p50)} fill="rgba(76, 201, 240, 0.22)" stroke="#4cc9f0" />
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
                fill={pt.is_hit ? "#4cc9f0" : "#fbbf24"}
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
      <text x={s.cx + 14} y={s.cy + 4} fill="#fde68a" fontSize={11}>SOL</text>
      <circle cx={st.cx} cy={st.cy} r={4} fill="#34d399" />
      <text x={st.cx + 7} y={st.cy + 4} fill="#6ee7b7" fontSize={10}>STEREO-A</text>
      <circle cx={e.cx} cy={e.cy} r={7} fill="#4cc9f0" stroke="#bae6fd" strokeWidth={1.2} />
      <text x={e.cx + 10} y={e.cy + 4} fill="#bae6fd" fontSize={11}>EARTH</text>
      <circle cx={m.cx} cy={m.cy} r={6} fill="#fb923c" stroke="#fed7aa" strokeWidth={1.1} />
      <text x={m.cx + 10} y={m.cy + 4} fill="#fed7aa" fontSize={11}>MARS</text>
    </svg>
  );
}

export function TwinView({
  clock,
  geometryEarth,
  geometryMars,
  geometryOrbits,
  bodiesState,
  cmes,
  obsMode,
  priorEnsemble,
  posteriorEnsemble,
  priorTrack,
  posteriorTrack,
  priorPoints,
  posteriorPoints,
  riskMars,
  hasPosterior,
  scaleMode,
  ensMode,
  force2D,
  trueScale,
  onToggleTrueScale,
}: TwinViewProps) {
  const webglAvailable = useMemo(() => detectWebGLSupport(), []);
  const reducedMotion = useMemo(() => prefersReducedMotion(), []);
  const [quality, setQuality] = useState<QualityTier>(() => selectQualityTier(60, reducedMotion));
  const [cameraPreset, setCameraPreset] = useState<CameraPreset>("cinematic");

  const usePosterior = ensMode === "posterior" && hasPosterior;
  const activeEnsemble = usePosterior ? posteriorEnsemble : priorEnsemble;
  const activeTrack = usePosterior ? posteriorTrack : priorTrack;
  const activePoints = usePosterior ? posteriorPoints : priorPoints;
  const effectiveScaleMode: DistanceScaleMode = trueScale ? "linear" : scaleMode;

  const gIdx = findNearestIndex(geometryEarth.timestamps, clock);
  const earthAu = bodiesState?.bodies?.earth?.position_au ?? geometryEarth.positions_au.earth?.[gIdx] ?? [1, 0, 0];
  const moonAu = bodiesState?.bodies?.moon?.position_au ?? geometryEarth.positions_au.moon?.[gIdx];
  const marsAu = bodiesState?.bodies?.mars?.position_au ?? geometryMars.positions_au.mars?.[gIdx] ?? [-1.5, 0, 0];

  const earthPos = scalePositionAu(earthAu, effectiveScaleMode);
  const marsPos = scalePositionAu(marsAu, effectiveScaleMode);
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
    () => (geometryEarth.positions_au.earth ?? []).map((p) => scalePositionAu(p, effectiveScaleMode)),
    [geometryEarth.positions_au.earth, effectiveScaleMode],
  );
  const marsTrail = useMemo(
    () => (geometryMars.positions_au.mars ?? []).map((p) => scalePositionAu(p, effectiveScaleMode)),
    [geometryMars.positions_au.mars, effectiveScaleMode],
  );

  const moonPos: [number, number, number] | null = moonAu
    ? (() => {
        const rawMoon = scalePositionAu(moonAu, effectiveScaleMode);
        if (trueScale) return rawMoon;
        const dx = rawMoon[0] - earthPos[0];
        const dy = rawMoon[1] - earthPos[1];
        const dz = rawMoon[2] - earthPos[2];
        const norm = Math.hypot(dx, dy, dz) || 1;
        return [
          earthPos[0] + (dx / norm) * 1.15,
          earthPos[1] + (dy / norm) * 1.15,
          earthPos[2] + (dz / norm) * 1.15,
        ];
      })()
    : null;

  const rIdx = findNearestIndex(riskMars.hours, clock);
  const marsRisk = riskMars.r_total[rIdx] ?? 0;
  const riskVis = riskColorAndLabel(marsRisk);

  const cmeRadius = useMemo(
    () => interpolatedRadiusAu(activeTrack.track, clock),
    [activeTrack.track, clock],
  );
  const show3D = webglAvailable && !force2D;

  return (
    <section aria-label="Heliocentric Twin" className="twin-backdrop">
      {/* Compact Twin Camera / Scale / Quality Toolbar */}
      <div className="hud-twin-toolbar">
        {!trueScale && (
          <span className="hud-badge hud-badge-amber">SHOWCASE SCALE: NOT TO SCALE</span>
        )}
        <button type="button" className="hud-btn" onClick={onToggleTrueScale}>
          {trueScale ? "Showcase scale" : "True scale"}
        </button>
        {show3D && (
          <div className="hud-seg" role="group" aria-label="Camera presets">
            {(
              [
                { id: "cinematic", label: "Cinematic" },
                { id: "top", label: "Top-down" },
                { id: "link", label: "Earth-Mars link" },
              ] as Array<{ id: CameraPreset; label: string }>
            ).map((p) => (
              <button
                key={p.id}
                type="button"
                className={`hud-seg-btn ${cameraPreset === p.id ? "active" : ""}`}
                onClick={() => setCameraPreset(p.id)}
              >
                {p.label}
              </button>
            ))}
          </div>
        )}
        <span className="hud-badge hud-badge-cyan">Quality: {quality.toUpperCase()}</span>
      </div>

      {show3D ? (
        <Suspense fallback={<div style={{ padding: 80, color: "#4cc9f0" }}>Loading 3D Twin...</div>}>
          <LazyTwinCanvasScene
            clock={clock}
            earthPos={earthPos}
            marsPos={marsPos}
            moonPos={moonPos}
            stereoPos={stereoPos}
            geometryOrbits={geometryOrbits}
            geometryEarth={geometryEarth}
            geometryMars={geometryMars}
            activeTrack={activeTrack}
            activePoints={activePoints}
            activeEnsemble={activeEnsemble}
            bodiesState={bodiesState}
            cmes={cmes}
            linkColor={riskVis.color}
            occluded={occluded}
            scaleMode={effectiveScaleMode}
            trueScale={trueScale}
            quality={quality}
            onQualityChange={setQuality}
            cameraPreset={cameraPreset}
            reducedMotion={reducedMotion}
          />
        </Suspense>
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
          halfAngleDeg={activeTrack.direction.half_angle_deg ?? 35}
          lonDeg={activeTrack.direction.lon_deg ?? 0}
          scaleMode={effectiveScaleMode}
          points={activePoints}
        />
      )}

      <TwinTelemetryPanels
        geometryMars={geometryMars}
        bodiesState={bodiesState}
        cmes={cmes}
        obsMode={obsMode}
        clock={clock}
        gIdx={gIdx}
      />
    </section>
  );
}
