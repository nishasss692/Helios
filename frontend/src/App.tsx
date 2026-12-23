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
    <div style={{ minHeight: "100vh", background: "#05070d", color: "#e2e8f0", fontFamily: "system-ui, sans-serif" }}>
      {/* Always-visible safety & provenance banner */}
      <header
        role="banner"
        style={{
          background: "#0f172a",
          borderBottom: "1px solid #1e293b",
          padding: "10px 18px",
          display: "flex",
          flexWrap: "wrap",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 10,
        }}
      >
        <div style={{ fontSize: 13 }}>
          <strong style={{ color: "#38bdf8", marginRight: 8 }}>HELIOS</strong>
          Synthetic jobs. Heuristic risk weights. Mode: <code>{obsMode}</code>. Replay clock:{" "}
          <code>{formatUtc(clock)}</code>.
          {isDemoMode() && (
            <span style={{ marginLeft: 8, padding: "2px 6px", borderRadius: 4, background: "#1e293b", fontSize: 11 }}>
              DEMO MODE (static)
            </span>
          )}
        </div>
        <nav role="tablist" aria-label="HELIOS views" style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
          {TABS.map((t, idx) => {
            const selected = activeTab === t.id;
            return (
              <button
                key={t.id}
                role="tab"
                type="button"
                aria-selected={selected}
                onClick={() => setActiveTab(t.id)}
                onKeyDown={(e) => {
                  if (e.key === "ArrowRight") setActiveTab(TABS[(idx + 1) % TABS.length].id);
                  if (e.key === "ArrowLeft") setActiveTab(TABS[(idx - 1 + TABS.length) % TABS.length].id);
                }}
                style={{
                  background: selected ? "#0284c7" : "#020617",
                  color: selected ? "#ffffff" : "#cbd5e1",
                  border: `1px solid ${selected ? "#38bdf8" : "#334155"}`,
                  borderRadius: 6,
                  padding: "6px 12px",
                  cursor: "pointer",
                  fontSize: 13,
                  fontWeight: selected ? 700 : 500,
                }}
              >
                {t.label}
              </button>
            );
          })}
        </nav>
      </header>

      <main style={{ maxWidth: 1200, margin: "0 auto", padding: 16 }}>
        {error && (
          <div
            role="alert"
            style={{
              padding: 12,
              borderRadius: 8,
              background: "rgba(239, 68, 68, 0.16)",
              border: "1px solid #ef4444",
              color: "#fecaca",
              marginBottom: 12,
            }}
          >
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
