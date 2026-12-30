import { Html } from "@react-three/drei";
import { formatUtc } from "../../lib/helpers";
import type { BodiesStatePayload, CmeItem, EnsembleSummary, GeometrySeries } from "../../types";

function Sparkline({
  values,
  color,
  conjunctionIndices,
  height = 22,
  width = 110,
}: {
  values: number[];
  color: string;
  conjunctionIndices?: number[];
  height?: number;
  width?: number;
}) {
  if (values.length < 2) return null;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = Math.max(max - min, 1e-6);
  const pts = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * width;
      const y = height - ((v - min) / span) * (height - 4) - 2;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  return (
    <svg width={width} height={height} style={{ display: "block" }}>
      {conjunctionIndices &&
        conjunctionIndices.map((idx) => {
          const x = (idx / (values.length - 1)) * width;
          return (
            <line
              key={idx}
              x1={x}
              y1={0}
              x2={x}
              y2={height}
              stroke="rgba(245, 158, 11, 0.35)"
              strokeWidth={1.5}
            />
          );
        })}
      <polyline points={pts} fill="none" stroke={color} strokeWidth={1.4} />
    </svg>
  );
}

const leaderCardStyle = (borderColor: string): React.CSSProperties => ({
  background: "rgba(6, 12, 26, 0.84)",
  backdropFilter: "blur(8px)",
  border: `1px solid ${borderColor}`,
  borderRadius: 5,
  padding: "4px 8px",
  fontSize: 9.5,
  lineHeight: 1.35,
  color: "#e2e8f0",
  pointerEvents: "none",
  whiteSpace: "nowrap",
  boxShadow: "0 4px 16px rgba(0, 0, 0, 0.55)",
});

export function Twin3DCallouts({
  earthPos,
  marsPos,
  bodiesState,
  cmes,
  clock,
  ensemble,
}: {
  earthPos: [number, number, number];
  marsPos: [number, number, number];
  bodiesState?: BodiesStatePayload;
  cmes: CmeItem[];
  clock: string;
  ensemble: EnsembleSummary;
}) {
  const clockMs = Date.parse(clock);
  const cmes72h = cmes.filter((c) => {
    const t = Date.parse(c.start_time);
    return !Number.isNaN(t) && t <= clockMs && clockMs - t <= 72 * 3600_000;
  });
  const latestCme = cmes72h[cmes72h.length - 1] ?? cmes[cmes.length - 1];
  const latA = latestCme?.latest_analysis;
  const enlilArrival =
    latestCme?.enlil_estimates?.[0]?.estimated_shock_arrival_time ??
    latestCme?.enlil_estimates?.[0]?.impact_list?.[0]?.arrivalTime ??
    null;

  const earthState = bodiesState?.bodies?.earth;
  const marsState = bodiesState?.bodies?.mars;

  return (
    <group>
      {/* SOL Callout with SVG leader line */}
      <Html position={[0.4, 2.35, 0]} center>
        <div className="hud-3d-callout" style={{ display: "flex", alignItems: "flex-end", gap: 4, pointerEvents: "none" }}>
          <svg width="24" height="22" style={{ overflow: "visible" }}>
            <polyline points="0,22 10,8 24,8" fill="none" stroke="#fbbf24" strokeWidth="1.2" />
            <circle cx="0" cy="22" r="2.2" fill="#fbbf24" />
          </svg>
          <div style={leaderCardStyle("rgba(251, 191, 36, 0.55)")}>
            <div style={{ fontWeight: 700, color: "#fde68a", fontSize: 10.5 }}>SOL · THE SUN</div>
            <div>72h CMEs: {cmes.length > 0 ? cmes72h.length : "feed unavailable"}</div>
            {latA ? (
              <div className="mono">
                v={latA.speed ?? "n/a"} km/s · w/2={latA.half_angle ?? "n/a"}°
              </div>
            ) : (
              <div>analysis: feed unavailable</div>
            )}
            <div className="mono">
              ENLIL: {enlilArrival ? formatUtc(enlilArrival) : "n/a"}
            </div>
          </div>
        </div>
      </Html>

      {/* EARTH Callout + Target Hit Probability */}
      <Html position={[earthPos[0], earthPos[1] - 1.35, earthPos[2]]} center>
        <div className="hud-3d-callout" style={{ display: "flex", alignItems: "flex-start", gap: 4, pointerEvents: "none" }}>
          <div style={leaderCardStyle("rgba(76, 201, 240, 0.6)")}>
            <div style={{ fontWeight: 700, color: "#4cc9f0", fontSize: 10.5 }}>EARTH</div>
            <div className="mono">
              {earthState
                ? `${earthState.distance_sun_au.toFixed(2)} AU · ${earthState.speed_kms.toFixed(2)} km/s`
                : "feed unavailable"}
            </div>
            <div style={{ color: "#7dd3fc" }}>
              CME hit prob: <strong>{(ensemble.hit_prob * 100).toFixed(1)}%</strong>
            </div>
          </div>
          <svg width="24" height="22" style={{ overflow: "visible" }}>
            <polyline points="0,8 14,8 24,0" fill="none" stroke="#4cc9f0" strokeWidth="1.2" />
            <circle cx="24" cy="0" r="2.2" fill="#4cc9f0" />
          </svg>
        </div>
      </Html>

      {/* MARS Callout */}
      <Html position={[marsPos[0], marsPos[1] + 1.25, marsPos[2]]} center>
        <div className="hud-3d-callout" style={{ display: "flex", alignItems: "flex-end", gap: 4, pointerEvents: "none" }}>
          <svg width="24" height="22" style={{ overflow: "visible" }}>
            <polyline points="0,22 10,8 24,8" fill="none" stroke="#fb923c" strokeWidth="1.2" />
            <circle cx="0" cy="22" r="2.2" fill="#fb923c" />
          </svg>
          <div style={leaderCardStyle("rgba(251, 146, 60, 0.6)")}>
            <div style={{ fontWeight: 700, color: "#fdba74", fontSize: 10.5 }}>MARS</div>
            <div className="mono">
              {marsState ? `${marsState.distance_sun_au.toFixed(2)} AU` : "1.52 AU"} · orbital path
            </div>
          </div>
        </div>
      </Html>
    </group>
  );
}

export function TwinTelemetryPanels({
  geometryMars,
  bodiesState,
  cmes,
  obsMode,
  clock,
  gIdx,
}: {
  geometryMars: GeometrySeries;
  bodiesState?: BodiesStatePayload;
  cmes: CmeItem[];
  obsMode: string;
  clock: string;
  gIdx: number;
}) {
  const lightTimesMin = (geometryMars.light_time_s ?? []).filter((_, i) => i % 3 === 0).map((s) => s / 60);
  const sepAngles = (geometryMars.sep_angle_deg ?? []).filter((_, i) => i % 3 === 0);
  const conjIndices = sepAngles
    .map((deg, idx) => (deg < 5.0 ? idx : -1))
    .filter((idx) => idx >= 0);

  const curSep = geometryMars.sep_angle_deg?.[gIdx];
  const curLtMin =
    bodiesState?.earth_mars_light_time_s != null
      ? bodiesState.earth_mars_light_time_s / 60
      : geometryMars.light_time_s?.[gIdx] != null
        ? geometryMars.light_time_s[gIdx] / 60
        : null;
  const curDistAu = bodiesState?.earth_mars_distance_au;
  const inConjunction = (geometryMars.conjunction_windows ?? []).length > 0 && curSep != null && curSep < 5.0;

  // Usable upstream observations at clock
  const usableShocks = cmes.flatMap((c) => c.linked_shocks ?? []);

  return (
    <>
      {/* Orbital Mechanics & Sparklines (bottom-right when Ops drawer is closed, or compact stack) */}
      <div className="hud-orbital-card">
        <div style={{ fontWeight: 700, fontSize: 10.5, color: "#4cc9f0", letterSpacing: "0.06em", marginBottom: 6 }}>
          ORBITAL MECHANICS & SPARKLINES
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6, fontSize: 10.5, marginBottom: 6 }}>
          <div>
            <span style={{ color: "#94a3b8" }}>E–M Dist: </span>
            <strong className="mono">{curDistAu != null ? `${curDistAu.toFixed(3)} AU` : "n/a"}</strong>
          </div>
          <div>
            <span style={{ color: "#94a3b8" }}>OWLT: </span>
            <strong className="mono">{curLtMin != null ? `${curLtMin.toFixed(1)} min` : "n/a"}</strong>
          </div>
          <div>
            <span style={{ color: "#94a3b8" }}>SEP: </span>
            <strong className="mono">{curSep != null ? `${curSep.toFixed(1)}°` : "n/a"}</strong>
          </div>
          <div>
            <span style={{ color: "#94a3b8" }}>Conj: </span>
            <strong style={{ color: inConjunction ? "#f59e0b" : "#86efac" }}>
              {inConjunction ? "▲ ACTIVE" : "● CLEAR"}
            </strong>
          </div>
        </div>
        <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
          <div>
            <div style={{ fontSize: 9, color: "#94a3b8" }}>Light Time (min)</div>
            <Sparkline values={lightTimesMin} color="#4cc9f0" />
          </div>
          <div>
            <div style={{ fontSize: 9, color: "#94a3b8" }}>SEP° (Conj &lt;5° shaded)</div>
            <Sparkline values={sepAngles} color="#fbbf24" conjunctionIndices={conjIndices} />
          </div>
        </div>
      </div>

      {/* Heliospheric Sensors & Illustrative Legend */}
      <div className="hud-sensors-card">
        <div style={{ fontWeight: 700, fontSize: 10.5, color: "#4cc9f0", letterSpacing: "0.06em", marginBottom: 4 }}>
          HELIOSPHERIC SENSORS ({obsMode.toUpperCase()})
        </div>
        <div style={{ fontSize: 10.5, color: "#cbd5e1", marginBottom: 6 }}>
          {usableShocks.length === 0
            ? `No upstream IPS usable at ${formatUtc(clock)}.`
            : usableShocks.map((s) => (
                <div key={s.activity_id} className="mono" style={{ color: "#6ee7b7" }}>
                  ● {s.location}: {s.activity_id}
                </div>
              ))}
        </div>
        <div style={{ borderTop: "1px solid rgba(148,163,184,0.18)", paddingTop: 4, fontSize: 9.5, color: "#94a3b8" }}>
          <strong>ILLUSTRATIVE:</strong> Sun wireframe shell, solar-wind chevrons, inner decorative ellipses.
        </div>
      </div>
    </>
  );
}
