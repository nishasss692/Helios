import { useEffect, useMemo, useRef, useState } from "react";
import { AgentConsoleView } from "./components/AgentConsoleView";
import { PlanApprovalView } from "./components/PlanApprovalView";
import { ResultsView } from "./components/ResultsView";
import { TimelineView } from "./components/TimelineView";
import { TwinView } from "./components/TwinView";
import { TwinTelemetryPanels } from "./components/twin/TwinHudOverlay";
import { isDemoMode, loadDemoDataSet, seekReplayClock, type DemoDataSet } from "./lib/api";
import {
  findNearestIndex,
  formatUtc,
  isHindsightEvent,
  isTruthVisible,
  riskColorAndLabel,
  type DistanceScaleMode,
} from "./lib/helpers";

type DrawerTab = "console" | "approval" | "timeline" | "results";

const DRAWER_TABS: Array<{ id: DrawerTab; label: string }> = [
  { id: "console", label: "Agent Console" },
  { id: "approval", label: "Plan & Approval" },
  { id: "timeline", label: "Timeline" },
  { id: "results", label: "Results" },
];

interface AppProps {
  initialData?: DemoDataSet;
}

export default function App({ initialData }: AppProps) {
  const [data, setData] = useState<DemoDataSet | null>(initialData ?? null);
  const [loading, setLoading] = useState<boolean>(!initialData);
  const [error, setError] = useState<string | null>(null);
  const [clock, setClock] = useState<string>(initialData?.clock1.clock ?? "2023-11-23T19:00:00+00:00");
  const [seeking, setSeeking] = useState<boolean>(false);

  // Twin HUD controls
  const [scaleMode, setScaleMode] = useState<DistanceScaleMode>("compressed");
  const [trueScale, setTrueScale] = useState<boolean>(false);
  const [ensMode, setEnsMode] = useState<"prior" | "posterior">("prior");
  const [force2D, setForce2D] = useState<boolean>(false);
  const [drawerOpen, setDrawerOpen] = useState<boolean>(false);
  const [drawerTab, setDrawerTab] = useState<DrawerTab>("console");
  const [revealTruth, setRevealTruth] = useState<boolean>(false);
  const [playing, setPlaying] = useState<boolean>(false);
  const scrubDebounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (initialData) return;
    let cancelled = false;
    setLoading(true);
    loadDemoDataSet()
      .then((loaded) => {
        if (cancelled) return;
        setData(loaded);
        setClock(loaded.clock1.clock);
        setError(null);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [initialData]);

  const activeBundle = useMemo(() => {
    if (!data) return null;
    const clkMs = Date.parse(clock);
    const c2Ms = Date.parse(data.clock2.clock);
    return !Number.isNaN(clkMs) && !Number.isNaN(c2Ms) && clkMs >= c2Ms ? data.clock2 : data.clock1;
  }, [data, clock]);

  const hasPosterior = Boolean(data && Date.parse(clock) >= Date.parse(data.clock2.clock));

  useEffect(() => {
    setEnsMode(hasPosterior ? "posterior" : "prior");
  }, [hasPosterior]);

  const hours = activeBundle?.risk["earth-demo"].risk.hours ?? [];
  const currentHourIdx = Math.max(
    0,
    hours.findIndex((h) => Date.parse(h) >= Date.parse(clock)),
  );

  // Smooth playback loop when Play is active
  useEffect(() => {
    if (!playing || hours.length === 0) return;
    const timer = setInterval(() => {
      setClock((prev) => {
        const idx = hours.findIndex((h) => Date.parse(h) >= Date.parse(prev));
        const nextIdx = idx < 0 || idx >= hours.length - 1 ? 0 : idx + 1;
        return hours[nextIdx];
      });
    }, 320);
    return () => clearInterval(timer);
  }, [playing, hours]);

  const handleSeekClock = async (nextClock: string) => {
    if (!data) return;
    setSeeking(true);
    setError(null);
    try {
      const resolved = await seekReplayClock(data.manifest.session_id, nextClock, Boolean(initialData));
      setClock(resolved);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSeeking(false);
    }
  };

  const obsMode = activeBundle?.obs_mode ?? data?.manifest.obs_mode ?? "latency";

  // Bottom-left Link Risk telemetry
  const gIdx = data ? findNearestIndex(data.geometryMars.timestamps, clock) : 0;
  const rIdx = activeBundle ? findNearestIndex(activeBundle.risk["mars-demo"].risk.hours, clock) : 0;
  const marsRisk = activeBundle?.risk["mars-demo"].risk.r_total[rIdx] ?? 0;
  const marsRiskVis = riskColorAndLabel(marsRisk);
  const sepAngle = data?.geometryMars.sep_angle_deg?.[gIdx];
  const lightTimeMin =
    data?.geometryMars.light_time_s?.[gIdx] != null ? data.geometryMars.light_time_s[gIdx] / 60 : null;
  const occluded = Boolean(data?.geometryMars.occluded?.[gIdx]);
  const earthPeakRisk = activeBundle
    ? Math.max(...activeBundle.risk["earth-demo"].risk.r_total)
    : 0;

  const visibleShocks = (data?.manifest.observed_shocks ?? []).filter((s) =>
    isTruthVisible(s.event_time, clock, revealTruth),
  );
  const hiddenShockCount = (data?.manifest.observed_shocks.length ?? 0) - visibleShocks.length;

  return (
    <div className="minimal-shell">
      {/* Full-bleed moving 3D/2D Twin */}
      {data && activeBundle && (
        <TwinView
          clock={clock}
          geometryEarth={data.geometryEarth}
          geometryMars={data.geometryMars}
          geometryOrbits={data.geometryOrbits}
          bodiesState={activeBundle.bodies_state}
          cmes={activeBundle.cmes?.cmes ?? []}
          obsMode={obsMode}
          priorEnsemble={data.clock1.ensemble}
          posteriorEnsemble={data.clock2.ensemble}
          priorTrack={data.clock1.track}
          posteriorTrack={data.clock2.track}
          priorPoints={data.clock1.points.points}
          posteriorPoints={data.clock2.points.points}
          riskMars={activeBundle.risk["mars-demo"].risk}
          hasPosterior={hasPosterior}
          scaleMode={scaleMode}
          ensMode={ensMode}
          force2D={force2D}
          trueScale={trueScale}
          onToggleTrueScale={() => setTrueScale(!trueScale)}
          drawerOpen={drawerOpen}
        />
      )}

      {/* Clean 2-Row Flat Aerospace Top Navbar */}
      <header role="banner" className="hud-topbar">
        <div className="hud-topbar-row1">
          <div className="hud-brand">
            <div className="hud-logo-group">
              <span className="hud-logo">SOLAR SYSTEM DIGITAL TWIN</span>
              <span className="hud-subtitle">REPLAY SIMULATION: SUN · EARTH · MARS</span>
            </div>
            <span className="hud-badge hud-badge-amber">Synthetic jobs</span>
            <span className="hud-badge hud-badge-cyan">{obsMode}</span>
            {isDemoMode() && <span className="hud-badge hud-badge-cyan">DEMO</span>}
            <span style={{ color: "#8b9bb0", fontSize: 11, marginLeft: 4 }}>
              Synthetic jobs. Heuristic risk weights. Mode: <code style={{ color: "#e6edf3" }}>{obsMode}</code>. Replay clock:{" "}
              <code style={{ color: "#00c8e6" }}>{formatUtc(clock)}</code>.
            </span>
          </div>
        </div>

        <div className="hud-topbar-row2">
          <nav role="tablist" aria-label="HELIOS views" className="hud-seg">
            {DRAWER_TABS.map((t, idx) => {
              const selected = drawerOpen && drawerTab === t.id;
              return (
                <button
                  key={t.id}
                  role="tab"
                  type="button"
                  aria-selected={selected}
                  className={`hud-seg-btn ${selected ? "active" : ""}`}
                  onClick={() => {
                    if (drawerOpen && drawerTab === t.id) {
                      setDrawerOpen(false);
                    } else {
                      setDrawerTab(t.id);
                      setDrawerOpen(true);
                    }
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "ArrowRight") {
                      setDrawerTab(DRAWER_TABS[(idx + 1) % DRAWER_TABS.length].id);
                      setDrawerOpen(true);
                    }
                    if (e.key === "ArrowLeft") {
                      setDrawerTab(DRAWER_TABS[(idx - 1 + DRAWER_TABS.length) % DRAWER_TABS.length].id);
                      setDrawerOpen(true);
                    }
                  }}
                >
                  {t.label}
                </button>
              );
            })}
          </nav>

          <div className="hud-controls-row">
            <div className="hud-seg" role="group" aria-label="Ensemble prior or posterior">
              <button
                type="button"
                className={`hud-seg-btn ${ensMode === "prior" ? "active" : ""}`}
                onClick={() => setEnsMode("prior")}
              >
                PRIOR
              </button>
              <button
                type="button"
                className={`hud-seg-btn ${ensMode === "posterior" && hasPosterior ? "active" : ""}`}
                disabled={!hasPosterior}
                onClick={() => setEnsMode("posterior")}
              >
                POSTERIOR
              </button>
            </div>

            <span className="hud-divider-v" aria-hidden="true" />

            <div className="hud-seg" role="group" aria-label="Distance scale">
              <button
                type="button"
                className={`hud-seg-btn ${scaleMode === "compressed" ? "active" : ""}`}
                onClick={() => setScaleMode("compressed")}
              >
                COMPRESSED
              </button>
              <button
                type="button"
                className={`hud-seg-btn ${scaleMode === "linear" ? "active" : ""}`}
                onClick={() => setScaleMode("linear")}
              >
                LINEAR
              </button>
            </div>

            <span className="hud-divider-v" aria-hidden="true" />

            <div className="hud-seg" role="group" aria-label="Renderer mode">
              <button
                type="button"
                className={`hud-seg-btn ${!force2D ? "active" : ""}`}
                onClick={() => setForce2D(false)}
              >
                3D
              </button>
              <button
                type="button"
                className={`hud-seg-btn ${force2D ? "active" : ""}`}
                onClick={() => setForce2D(true)}
              >
                2D
              </button>
            </div>
          </div>
        </div>
      </header>

      {error && (
        <div
          role="alert"
          style={{
            position: "fixed",
            top: 66,
            left: 14,
            zIndex: 40,
            padding: "8px 12px",
            borderRadius: 8,
            background: "rgba(239,68,68,0.22)",
            border: "1px solid #ef4444",
            color: "#fecaca",
            fontSize: 12,
          }}
        >
          {error}
        </div>
      )}

      {loading && (
        <div role="status" style={{ position: "fixed", top: 80, left: 20, zIndex: 40 }}>
          Loading HELIOS replay data...
        </div>
      )}

      {/* Row 2: Main Stage (holds Ops Drawer cleanly above Bottom Dock) */}
      <div className="hud-main-stage">
        {data && activeBundle && drawerOpen && (
          <aside className="hud-ops-drawer" aria-label="Mission Operations">
            <div style={{ padding: "10px 12px", borderBottom: "1px solid #1e2d3d", flexShrink: 0 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong style={{ fontSize: 13 }}>Mission Operations</strong>
                <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  <span className={`hud-badge ${activeBundle.run.result.verifier?.passed ? "hud-badge-green" : "hud-badge-amber"}`}>
                    {activeBundle.run.result.verifier?.passed ? "VERIFIER PASS" : "VERIFIER FAIL"}
                  </span>
                  <span style={{ fontSize: 11, color: "#8b9bb0" }}>{activeBundle.run.status}</span>
                  <button type="button" className="hud-btn" style={{ padding: "2px 7px", fontSize: 11 }} onClick={() => setDrawerOpen(false)}>
                    ×
                  </button>
                </div>
              </div>
            </div>

            <div className="hud-ops-body">
              {drawerTab === "console" && (
                <AgentConsoleView
                  sessionId={data.manifest.session_id}
                  cmeId={data.manifest.cme_id}
                  clock={clock}
                  initialRun={activeBundle.run}
                  frozenPlanId={activeBundle === data.clock2 ? data.clock1.plan.plan_id : undefined}
                  demoToolCalls={data.toolCalls}
                />
              )}

              {drawerTab === "approval" && (
                <PlanApprovalView
                  plan={activeBundle.plan}
                  diffVsPrior={activeBundle.diff_vs_prior}
                  acceptedRisks={activeBundle.run.result.accepted_risks ?? []}
                />
              )}

              {drawerTab === "timeline" && (
                <TimelineView
                  clock={clock}
                  clocks={data.manifest.clocks}
                  onSeekClock={handleSeekClock}
                  riskEarth={activeBundle.risk["earth-demo"].risk}
                  riskMars={activeBundle.risk["mars-demo"].risk}
                  geometryMars={data.geometryMars}
                  plan={activeBundle.plan}
                  ensemble={activeBundle.ensemble}
                  observedShocks={data.manifest.observed_shocks}
                  seeking={seeking}
                  revealTruthControlled={revealTruth}
                  hideScrubber
                />
              )}

              {drawerTab === "results" && <ResultsView results={data.results} />}
            </div>
          </aside>
        )}
      </div>

      {/* Row 3: Bottom 3-Column Aerospace Telemetry Dock */}
      {data && activeBundle && (
        <div className="hud-bottom-dock">
          {/* Column 1: Earth-Mars Link Risk */}
          <div className="hud-panel">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
              <strong style={{ fontSize: 12.5 }}>Earth–Mars Link Risk</strong>
              <span className="mono" style={{ color: marsRiskVis.color, fontWeight: 700 }}>
                {marsRiskVis.icon} r = {marsRisk.toFixed(2)}
              </span>
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, marginBottom: 8 }}>
              <div>
                <div style={{ fontSize: 10, color: "#8b9bb0" }}>SEP ANGLE</div>
                <div className="mono" style={{ color: "#00c8e6", fontWeight: 600 }}>
                  {sepAngle != null ? `${sepAngle.toFixed(1)}°` : "n/a"}
                </div>
              </div>
              <div>
                <div style={{ fontSize: 10, color: "#8b9bb0" }}>LIGHT TIME</div>
                <div className="mono" style={{ fontWeight: 600 }}>
                  {lightTimeMin != null ? `${lightTimeMin.toFixed(1)} min` : "n/a"}
                </div>
              </div>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10, color: "#8b9bb0", marginBottom: 3 }}>
              <span>EARTH-DEMO</span>
              <span style={{ color: "#f59e0b" }}>{earthPeakRisk.toFixed(2)} PEAK</span>
            </div>
            <div style={{ display: "flex", height: 6, borderRadius: 2, overflow: "hidden", marginBottom: 8 }}>
              {activeBundle.risk["earth-demo"].risk.r_total.filter((_, i) => i % 4 === 0).map((r, i) => (
                <div key={i} style={{ flex: 1, background: riskColorAndLabel(r).color }} />
              ))}
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, color: "#8b9bb0" }}>
              <span>Occultation: <strong style={{ color: occluded ? "#ef4444" : "#e6edf3" }}>{occluded ? "Occluded" : "Clear"}</strong></span>
              <code style={{ color: "#00c8e6" }}>{activeBundle.ensemble.ensemble_id.slice(0, 10)}</code>
            </div>
          </div>

          {/* Column 2: Replay Clock & Scrubber */}
          <div className="hud-panel">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 6 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <button
                  type="button"
                  className="hud-btn"
                  onClick={() => setPlaying(!playing)}
                  aria-label={playing ? "Pause replay" : "Play replay"}
                  style={{ padding: "3px 8px" }}
                >
                  {playing ? "⏸" : "▶"}
                </button>
                <span style={{ fontSize: 11, fontWeight: 700, letterSpacing: "0.05em", color: "#e6edf3" }}>
                  REPLAY CLOCK
                </span>
                {seeking && <span style={{ fontSize: 11, color: "#00c8e6" }}>Seeking...</span>}
              </div>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 5, fontSize: 11, color: "#8b9bb0", cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={revealTruth}
                  onChange={(e) => setRevealTruth(e.target.checked)}
                />
                Reveal truth (hindsight)
              </label>
            </div>

            <input
              type="range"
              aria-label="Replay clock scrubber"
              min={0}
              max={Math.max(0, hours.length - 1)}
              value={currentHourIdx}
              onChange={(e) => {
                setPlaying(false);
                const idx = Number(e.target.value);
                if (scrubDebounceRef.current) clearTimeout(scrubDebounceRef.current);
                scrubDebounceRef.current = setTimeout(() => {
                  if (hours[idx]) handleSeekClock(hours[idx]);
                }, 100);
              }}
              style={{ width: "100%", marginBottom: 6 }}
            />

            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center", justifyContent: "space-between" }}>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {data.manifest.clocks.map((c) => (
                  <button
                    key={c.id}
                    type="button"
                    className="hud-btn"
                    onClick={() => {
                      setPlaying(false);
                      handleSeekClock(c.clock);
                    }}
                    style={{
                      fontSize: 11,
                      padding: "3px 8px",
                      borderColor: Date.parse(clock) === Date.parse(c.clock) ? "#00c8e6" : undefined,
                      color: Date.parse(clock) === Date.parse(c.clock) ? "#00c8e6" : undefined,
                    }}
                  >
                    {c.label}
                  </button>
                ))}
              </div>
              <div style={{ fontSize: 11, color: "#8b9bb0" }}>
                {visibleShocks.length === 0
                  ? hiddenShockCount > 0
                    ? `${hiddenShockCount} shock hidden`
                    : ""
                  : visibleShocks.map((s) => (
                      <span key={s.id} style={{ color: isHindsightEvent(s.event_time, clock) ? "#f59e0b" : "#22c55e" }}>
                        {s.id} {isHindsightEvent(s.event_time, clock) ? "[HINDSIGHT — AFTER CLOCK]" : ""}
                      </span>
                    ))}
              </div>
            </div>
          </div>

          {/* Column 3: Orbital Mechanics & Heliospheric Sensors */}
          <TwinTelemetryPanels
            geometryMars={data.geometryMars}
            bodiesState={activeBundle.bodies_state}
            cmes={activeBundle.cmes?.cmes ?? []}
            obsMode={obsMode}
            clock={clock}
            gIdx={Math.max(0, findNearestIndex(data.geometryMars.timestamps, clock))}
          />
        </div>
      )}
    </div>
  );
}
