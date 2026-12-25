import { useEffect, useRef, useState } from "react";
import {
  formatUtc,
  isHindsightEvent,
  isTruthVisible,
  riskColorAndLabel,
} from "../lib/helpers";
import type {
  EnsembleSummary,
  GeometrySeries,
  ObservedShock,
  PlanRecord,
  RiskSeries,
} from "../types";

interface TimelineViewProps {
  clock: string;
  clocks: Array<{ id: string; clock: string; label: string }>;
  onSeekClock: (clockIso: string) => void;
  riskEarth: RiskSeries;
  riskMars: RiskSeries;
  geometryMars: GeometrySeries;
  plan: PlanRecord;
  ensemble: EnsembleSummary;
  observedShocks: ObservedShock[];
  seeking: boolean;
  revealTruthControlled?: boolean;
  hideScrubber?: boolean;
}

export function TimelineView({
  clock,
  clocks,
  onSeekClock,
  riskEarth,
  riskMars,
  geometryMars,
  plan,
  ensemble,
  observedShocks,
  seeking,
  revealTruthControlled,
  hideScrubber = false,
}: TimelineViewProps) {
  const [localRevealTruth, setLocalRevealTruth] = useState(false);
  const revealTruth = revealTruthControlled ?? localRevealTruth;
  const hours = riskEarth.hours;
  const externalIdx = Math.max(
    0,
    hours.findIndex((h) => Date.parse(h) >= Date.parse(clock)),
  );
  const [scrubIdx, setScrubIdx] = useState(externalIdx);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    setScrubIdx(externalIdx);
  }, [externalIdx]);

  useEffect(() => {
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, []);
  const startMs = hours.length > 0 ? Date.parse(hours[0]) : Date.parse(clock);
  const endMs = hours.length > 1 ? Date.parse(hours[hours.length - 1]) : startMs + 3600_000;
  const spanMs = Math.max(endMs - startMs, 1);

  const pctForIso = (iso: string) => {
    const ms = Date.parse(iso);
    if (Number.isNaN(ms)) return 0;
    return Math.max(0, Math.min(100, ((ms - startMs) / spanMs) * 100));
  };

  const sliderIdx = Math.max(
    0,
    hours.findIndex((h) => Date.parse(h) >= Date.parse(clock)),
  );

  const visibleShocks = observedShocks.filter((s) =>
    isTruthVisible(s.event_time, clock, revealTruth),
  );
  const hiddenCount = observedShocks.length - visibleShocks.length;

  return (
    <section aria-label="Mission Timeline">
      {!hideScrubber && (
      <div style={panelStyle}>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center", justifyContent: "space-between" }}>
          <div>
            <strong>Replay Scrubber</strong> · Clock: <code>{formatUtc(clock)}</code>
            {seeking && <span style={{ marginLeft: 8, color: "#38bdf8" }}>Seeking...</span>}
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            {clocks.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => onSeekClock(c.clock)}
                style={{
                  ...btnStyle,
                  borderColor: Date.parse(clock) === Date.parse(c.clock) ? "#38bdf8" : "#334155",
                }}
              >
                {c.label}
              </button>
            ))}
            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13, cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={revealTruth}
                onChange={(e) => setLocalRevealTruth(e.target.checked)}
              />
              Reveal truth (hindsight)
            </label>
          </div>
        </div>

        <input
          type="range"
          aria-label="Replay clock scrubber"
          min={0}
          max={Math.max(0, hours.length - 1)}
          value={scrubIdx}
          onChange={(e) => {
            const idx = Number(e.target.value);
            setScrubIdx(idx);
            if (debounceRef.current) clearTimeout(debounceRef.current);
            debounceRef.current = setTimeout(() => {
              if (hours[idx]) onSeekClock(hours[idx]);
            }, 120);
          }}
          style={{ width: "100%", marginTop: 12 }}
        />
        <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8, fontSize: 11, color: "#94a3b8" }}>
          <span>{formatUtc(hours[0])}</span>
          <span>{formatUtc(hours[hours.length - 1])}</span>
        </div>
      </div>
      )}

      {/* Hourly Risk Heatmaps */}
      <div style={panelStyle}>
        <h3 style={h3Style}>Hourly Risk Heatmap & Conjunction Shading</h3>
        {[
          { label: "earth-demo", series: riskEarth, conj: [] as GeometrySeries["conjunction_windows"] },
          { label: "mars-demo", series: riskMars, conj: geometryMars.conjunction_windows ?? [] },
        ].map((row) => (
          <div key={row.label} style={{ marginBottom: 12 }}>
            <div style={{ fontSize: 12, marginBottom: 4, color: "#cbd5e1" }}>
              <strong>{row.label}</strong>
              {row.conj.length > 0 ? ` · Conjunction windows: ${row.conj.length}` : " · No conjunction"}
            </div>
            <div style={{ position: "relative", display: "flex", height: 22, borderRadius: 4, overflow: "hidden", border: "1px solid #1e293b" }}>
              {row.series.r_total.map((r, i) => {
                const vis = riskColorAndLabel(r);
                return (
                  <div
                    key={i}
                    title={`${formatUtc(row.series.hours[i])} · ${vis.label} (R=${r.toFixed(3)})`}
                    style={{ flex: 1, background: vis.color, opacity: 0.78, borderRight: "1px solid rgba(5,7,13,0.25)" }}
                  />
                );
              })}
              {row.conj.map((c, idx) => {
                const cs = Array.isArray(c) ? c[0] : c.start;
                const ce = Array.isArray(c) ? c[1] : c.end;
                const left = pctForIso(cs);
                const width = Math.max(1, pctForIso(ce) - left);
                return (
                  <div
                    key={idx}
                    title={`Conjunction: ${formatUtc(cs)} .. ${formatUtc(ce)}`}
                    style={{
                      position: "absolute",
                      top: 0,
                      bottom: 0,
                      left: `${left}%`,
                      width: `${width}%`,
                      background: "repeating-linear-gradient(45deg, rgba(148,163,184,0.45), rgba(148,163,184,0.45) 4px, transparent 4px, transparent 8px)",
                    }}
                  />
                );
              })}
              <div
                aria-hidden="true"
                style={{
                  position: "absolute",
                  top: 0,
                  bottom: 0,
                  left: `${pctForIso(clock)}%`,
                  width: 2,
                  background: "#ffffff",
                }}
              />
            </div>
          </div>
        ))}
        <div style={{ fontSize: 12, color: "#94a3b8", display: "flex", gap: 14, flexWrap: "wrap" }}>
          <span>● Low (&lt;0.05)</span>
          <span>▲ Elevated (0.05–0.25)</span>
          <span>■ High (≥0.25)</span>
          <span>White line = replay clock</span>
        </div>
      </div>

      {/* Plan Windows & Ensemble Quantiles */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 12 }}>
        <div style={panelStyle}>
          <h3 style={h3Style}>Plan Windows ({plan.plan_id})</h3>
          {(plan.plan_json.schedule_plan.assignments ?? []).map((a) => {
            const left = a.window_start ? pctForIso(a.window_start) : 0;
            const width = a.window_start && a.window_end ? Math.max(2, pctForIso(a.window_end) - left) : 0;
            const vis = riskColorAndLabel(a.loss_prob ?? 0);
            return (
              <div key={a.job_id} style={{ marginBottom: 10 }}>
                <div style={{ fontSize: 12, display: "flex", justifyContent: "space-between" }}>
                  <span><strong>{a.job_id}</strong> ({a.action})</span>
                  <span style={{ color: vis.color }}>{vis.icon} loss={a.loss_prob?.toFixed(3) ?? "n/a"}</span>
                </div>
                <div style={{ position: "relative", height: 14, background: "#020617", borderRadius: 4, marginTop: 4 }}>
                  {width > 0 && (
                    <div
                      style={{
                        position: "absolute",
                        left: `${left}%`,
                        width: `${width}%`,
                        top: 2,
                        bottom: 2,
                        background: vis.color,
                        borderRadius: 3,
                      }}
                    />
                  )}
                </div>
                <div style={{ fontSize: 11, color: "#94a3b8" }}>
                  {formatUtc(a.window_start)} .. {formatUtc(a.window_end)}
                </div>
              </div>
            );
          })}
        </div>

        <div style={panelStyle}>
          <h3 style={h3Style}>Ensemble Arrival Quantiles & Observed Shocks</h3>
          <div style={{ fontSize: 13, marginBottom: 10 }}>
            <div><strong>{ensemble.ensemble_id}</strong> (hit_prob={(ensemble.hit_prob * 100).toFixed(1)}%)</div>
            <div>q05: {formatUtc(ensemble.quantiles_arrival.p05)}</div>
            <div>q50: {formatUtc(ensemble.quantiles_arrival.p50)}</div>
            <div>q95: {formatUtc(ensemble.quantiles_arrival.p95)}</div>
          </div>

          <div style={{ borderTop: "1px solid #1e293b", paddingTop: 8 }}>
            <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>Observed Shocks</div>
            {visibleShocks.length === 0 ? (
              <div style={{ fontSize: 12, color: "#94a3b8" }}>
                {hiddenCount > 0
                  ? `${hiddenCount} future shock(s) hidden at as_of=${formatUtc(clock)}. Enable "Reveal truth (hindsight)" to inspect.`
                  : "No observed shocks recorded."}
              </div>
            ) : (
              visibleShocks.map((s) => {
                const hindsight = isHindsightEvent(s.event_time, clock);
                return (
                  <div
                    key={s.id}
                    style={{
                      fontSize: 12,
                      padding: 6,
                      borderRadius: 6,
                      background: hindsight ? "rgba(245, 158, 11, 0.16)" : "rgba(34, 197, 94, 0.14)",
                      border: `1px solid ${hindsight ? "#f59e0b" : "#22c55e"}`,
                      marginBottom: 6,
                    }}
                  >
                    <strong>{s.id}</strong> ({s.location}) @ {formatUtc(s.event_time)}{" "}
                    {hindsight && (
                      <span style={{ color: "#fbbf24", fontWeight: 700 }}>
                        [HINDSIGHT — AFTER CLOCK]
                      </span>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>
    </section>
  );
}

const panelStyle: React.CSSProperties = {
  background: "#0b0f17",
  border: "1px solid #1e293b",
  borderTop: "2px solid rgba(34, 211, 238, 0.35)",
  borderRadius: 6,
  padding: 16,
  marginBottom: 14,
};

const h3Style: React.CSSProperties = {
  margin: "0 0 12px 0",
  fontSize: 13.5,
  fontWeight: 700,
  textTransform: "uppercase",
  letterSpacing: "0.06em",
  color: "#22d3ee",
};

const btnStyle: React.CSSProperties = {
  background: "#111827",
  color: "#f8fafc",
  border: "1px solid #334155",
  borderRadius: 4,
  padding: "6px 11px",
  cursor: "pointer",
  fontSize: 12,
};
