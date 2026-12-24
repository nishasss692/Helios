import { useEffect, useMemo, useState } from "react";
import { AgentConsoleView } from "./components/AgentConsoleView";
import { PlanApprovalView } from "./components/PlanApprovalView";
import { ResultsView } from "./components/ResultsView";
import { TimelineView } from "./components/TimelineView";
import { TwinView } from "./components/TwinView";
import { isDemoMode, loadDemoDataSet, seekReplayClock, type DemoDataSet } from "./lib/api";
import { formatUtc } from "./lib/helpers";

type TabId = "twin" | "timeline" | "console" | "approval" | "results";

const TABS: Array<{ id: TabId; label: string }> = [
  { id: "twin", label: "Twin" },
  { id: "timeline", label: "Timeline" },
  { id: "console", label: "Agent Console" },
  { id: "approval", label: "Plan & Approval" },
  { id: "results", label: "Results" },
];

interface AppProps {
  initialData?: DemoDataSet;
}

export default function App({ initialData }: AppProps) {
  const [data, setData] = useState<DemoDataSet | null>(initialData ?? null);
  const [loading, setLoading] = useState<boolean>(!initialData);
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<TabId>("twin");
  const [clock, setClock] = useState<string>(initialData?.clock1.clock ?? "2023-11-23T19:00:00+00:00");
  const [seeking, setSeeking] = useState<boolean>(false);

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

  return (
    <div className="helios-shell">
      {/* Always-visible safety & provenance banner */}
      <header role="banner" className="helios-banner">
        <div className="helios-brand">
          <span className="helios-brand-mark">◈ HELIOS OPS</span>
          <span>
            Synthetic jobs. Heuristic risk weights. Mode: <code>{obsMode}</code>. Replay clock:{" "}
            <code>{formatUtc(clock)}</code>.
          </span>
        </div>
        {isDemoMode() && <span className="helios-pill">STATIC DEMO MODE</span>}
      </header>

      <aside className="helios-sidebar">
        <nav role="tablist" aria-label="HELIOS views" className="helios-tabs">
          {TABS.map((t, idx) => {
            const selected = activeTab === t.id;
            return (
              <button
                key={t.id}
                role="tab"
                type="button"
                aria-selected={selected}
                className="helios-tab"
                onClick={() => setActiveTab(t.id)}
                onKeyDown={(e) => {
                  if (e.key === "ArrowRight" || e.key === "ArrowDown") {
                    setActiveTab(TABS[(idx + 1) % TABS.length].id);
                  }
                  if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
                    setActiveTab(TABS[(idx - 1 + TABS.length) % TABS.length].id);
                  }
                }}
              >
                {t.label}
              </button>
            );
          })}
        </nav>

        <div className="helios-sidebar-meta">
          <div style={{ color: "#f59e0b", fontWeight: 700, marginBottom: 4 }}>MISSION TELEMETRY</div>
          <div>CME: <span className="mono">{data?.manifest.cme_id ?? "n/a"}</span></div>
          <div>Mode: <span className="mono">{obsMode}</span></div>
          <div>Clock: <span className="mono">{formatUtc(clock)}</span></div>
        </div>
      </aside>

      <main className="helios-main">
        {error && (
          <div role="alert" className="helios-alert-error">
            {error}
          </div>
        )}

        {loading && <div role="status">Loading HELIOS replay data...</div>}

        {!loading && (!data || !activeBundle) && (
          <div style={{ padding: 20, color: "#94a3b8" }}>No replay data loaded.</div>
        )}

        {!loading && data && activeBundle && (
          <>
            {activeTab === "twin" && (
              <TwinView
                clock={clock}
                geometryEarth={data.geometryEarth}
                geometryMars={data.geometryMars}
                priorEnsemble={data.clock1.ensemble}
                posteriorEnsemble={data.clock2.ensemble}
                priorTrack={data.clock1.track}
                posteriorTrack={data.clock2.track}
                priorPoints={data.clock1.points.points}
                posteriorPoints={data.clock2.points.points}
                riskMars={activeBundle.risk["mars-demo"].risk}
                hasPosterior={Date.parse(clock) >= Date.parse(data.clock2.clock)}
              />
            )}

            {activeTab === "timeline" && (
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
              />
            )}

            {activeTab === "console" && (
              <AgentConsoleView
                sessionId={data.manifest.session_id}
                cmeId={data.manifest.cme_id}
                clock={clock}
                initialRun={activeBundle.run}
                frozenPlanId={activeBundle === data.clock2 ? data.clock1.plan.plan_id : undefined}
                demoToolCalls={data.toolCalls}
              />
            )}

            {activeTab === "approval" && (
              <PlanApprovalView
                plan={activeBundle.plan}
                diffVsPrior={activeBundle.diff_vs_prior}
                acceptedRisks={activeBundle.run.result.accepted_risks ?? []}
              />
            )}

            {activeTab === "results" && <ResultsView results={data.results} />}
          </>
        )}
      </main>
    </div>
  );
}
