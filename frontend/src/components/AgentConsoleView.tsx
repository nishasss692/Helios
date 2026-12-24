import { useEffect, useState } from "react";
import { fetchRunStatus, fetchToolCall, isDemoMode, pollRunEvents, startAgentRun } from "../lib/api";
import { formatUtc } from "../lib/helpers";
import type { RunPayload, ToolCallRecord } from "../types";

interface AgentConsoleViewProps {
  sessionId: string;
  cmeId: string;
  clock: string;
  initialRun: RunPayload;
  frozenPlanId?: string;
  demoToolCalls?: Record<string, ToolCallRecord>;
}

const TOKEN_SPLIT_RE = /(\{\{[a-zA-Z0-9_]+\.[^}]+\}\})/g;

function resolvePath(obj: unknown, pathParts: string[]): string {
  let cur: unknown = obj;
  for (const part of pathParts) {
    if (cur === null || cur === undefined) return "n/a";
    if (Array.isArray(cur)) {
      const idx = Number(part);
      cur = Number.isInteger(idx) ? cur[idx] : undefined;
    } else if (typeof cur === "object") {
      cur = (cur as Record<string, unknown>)[part];
    } else {
      return "n/a";
    }
  }
  if (cur === null || cur === undefined) return "n/a";
  if (typeof cur === "object") return JSON.stringify(cur);
  return String(cur);
}

export function AgentConsoleView({
  sessionId,
  cmeId,
  clock,
  initialRun,
  frozenPlanId,
  demoToolCalls,
}: AgentConsoleViewProps) {
  const [run, setRun] = useState<RunPayload>(initialRun);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [drawerTc, setDrawerTc] = useState<ToolCallRecord | null>(null);
  const [drawerLoading, setDrawerLoading] = useState(false);

  useEffect(() => {
    setRun(initialRun);
  }, [initialRun]);

  const handleStartRun = async () => {
    setError(null);
    if (isDemoMode()) {
      setRun(initialRun);
      return;
    }
    setRunning(true);
    try {
      const { run_id } = await startAgentRun(sessionId, "earth-demo", cmeId, clock, frozenPlanId);
      let afterSeq = 0;
      let latest = await fetchRunStatus(run_id);
      let events = await pollRunEvents(run_id, afterSeq);
      for (let i = 0; i < 25; i += 1) {
        if (latest.status !== "queued" && latest.status !== "running") break;
        await new Promise((r) => setTimeout(r, 400));
        const more = await pollRunEvents(run_id, afterSeq);
        if (more.length > 0) {
          events = [...events, ...more];
          afterSeq = events[events.length - 1].seq;
        }
        latest = await fetchRunStatus(run_id);
      }
      setRun({ ...latest, events });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setRunning(false);
    }
  };

  const openToolCall = async (tcId: string) => {
    setDrawerLoading(true);
    setError(null);
    try {
      const rec = await fetchToolCall(tcId, demoToolCalls);
      setDrawerTc(rec);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setDrawerLoading(false);
    }
  };

  const renderBriefWithLinks = () => {
    const raw = run.result.raw_brief;
    const rendered = run.result.rendered_brief ?? "No brief available.";
    if (!raw || !demoToolCalls) {
      return <pre style={preStyle}>{rendered}</pre>;
    }
    const parts = raw.split(TOKEN_SPLIT_RE);
    return (
      <div style={briefBoxStyle}>
        {parts.map((part, idx) => {
          if (part.startsWith("{{") && part.endsWith("}}")) {
            const inner = part.slice(2, -2);
            const [tcId, ...rest] = inner.split(".");
            const tc = demoToolCalls[tcId];
            const val = tc
              ? resolvePath(rest[0] === "result" ? tc.outputs : tc, rest[0] === "result" ? rest.slice(1) : rest)
              : part;
            return (
              <button
                key={idx}
                type="button"
                onClick={() => openToolCall(tcId)}
                title={`Provenance: ${inner} (click to inspect ${tcId})`}
                style={tokenBtnStyle}
              >
                {val}
              </button>
            );
          }
          return <span key={idx}>{part}</span>;
        })}
      </div>
    );
  };

  return (
    <section
      aria-label="Agent Console"
      style={{
        display: "grid",
        gridTemplateColumns: drawerTc ? "repeat(auto-fit, minmax(300px, 1fr))" : "1fr",
        gap: 14,
      }}
    >
      <div style={{ minWidth: 0 }}>
        <div style={panelStyle}>
          <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
            <div>
              <strong>Run:</strong> <code>{run.run_id}</code> · Status:{" "}
              <span style={{ color: run.status === "awaiting_approval" ? "#22c55e" : "#f59e0b", fontWeight: 700 }}>
                {run.status}
              </span>
              {run.result.plan_id && <> · Plan: <code>{run.result.plan_id}</code></>}
            </div>
            <button type="button" onClick={handleStartRun} disabled={running} style={btnStyle}>
              {running ? "Running crew..." : isDemoMode() ? "Replay Demo Run Trace" : "Start Agent Run"}
            </button>
          </div>
          {error && <div role="alert" style={errorStyle}>{error}</div>}
          {run.result.why_no_revision_helped && (
            <div style={{ marginTop: 8, fontSize: 13, color: "#fbbf24" }}>
              Escalation reason: {run.result.why_no_revision_helped}
            </div>
          )}
        </div>

        {/* Agent Event Trace */}
        <div style={panelStyle}>
          <h3 style={h3Style}>Agent Execution Trace ({run.events.length} events)</h3>
          <div style={{ overflowX: "auto" }}>
            <table style={tableStyle}>
              <thead>
                <tr>
                  <th style={thStyle}>Seq</th>
                  <th style={thStyle}>Agent</th>
                  <th style={thStyle}>State</th>
                  <th style={thStyle}>Tool Calls</th>
                  <th style={thStyle}>Duration</th>
                </tr>
              </thead>
              <tbody>
                {run.events.map((ev) => (
                  <tr key={ev.seq}>
                    <td style={tdStyle}>{ev.seq}</td>
                    <td style={tdStyle}><strong>{ev.agent}</strong></td>
                    <td style={tdStyle}>{ev.state}</td>
                    <td style={tdStyle}>
                      {ev.tool_call_ids.length === 0 ? (
                        <span style={{ color: "#64748b" }}>—</span>
                      ) : (
                        ev.tool_call_ids.map((tid) => (
                          <button key={tid} type="button" onClick={() => openToolCall(tid)} style={tcPillStyle}>
                            {tid}
                          </button>
                        ))
                      )}
                    </td>
                    <td style={tdStyle}>{ev.duration_ms.toFixed(1)} ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* Red Team & Verifier */}
        <div style={panelStyle}>
          <h3 style={h3Style}>
            Red Team Table & Verifier ({run.result.verifier?.passed ? "✓ Verifier PASSED" : "■ Verifier FAILED"})
          </h3>
          <div style={{ overflowX: "auto" }}>
            <table style={tableStyle}>
              <thead>
                <tr>
                  <th style={thStyle}>Scenario</th>
                  <th style={thStyle}>Role</th>
                  <th style={thStyle}>Loss Fractions</th>
                  <th style={thStyle}>Outcome / Feasibility</th>
                </tr>
              </thead>
              <tbody>
                {(run.result.redteam?.matrix ?? []).map((row) => (
                  <tr key={row.scenario}>
                    <td style={tdStyle}><code>{row.scenario}</code></td>
                    <td style={tdStyle}>{row.role ?? "storm_gate"}</td>
                    <td style={tdStyle}><code>{JSON.stringify(row.job_loss_fractions ?? {})}</code></td>
                    <td style={tdStyle}>
                      {row.role === "resilience"
                        ? `alt_window=${JSON.stringify(row.alternative_feasible_window ?? {})}`
                        : (row.failed_jobs?.length ?? 0) === 0
                          ? "● PASS"
                          : `■ FAILED: ${row.failed_jobs?.join(", ")} (${JSON.stringify(row.feasibility ?? {})})`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* Rendered Brief with clickable provenance tokens */}
        <div style={panelStyle}>
          <h3 style={h3Style}>Operator Brief (click any highlighted value to inspect tool_call)</h3>
          {renderBriefWithLinks()}
        </div>
      </div>

      {/* Tool Call Side Drawer */}
      {drawerTc && (
        <aside aria-label="Tool Call Provenance Drawer" style={{ ...panelStyle, height: "fit-content", position: "sticky", top: 12 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
            <strong>Tool Call Drawer</strong>
            <button type="button" onClick={() => setDrawerTc(null)} style={btnStyle}>Close</button>
          </div>
          {drawerLoading ? (
            <div>Loading tool call...</div>
          ) : (
            <div style={{ fontSize: 12 }}>
              <div><strong>ID:</strong> <code>{drawerTc.tool_call_id}</code></div>
              <div><strong>Tool:</strong> {drawerTc.tool_name} ({drawerTc.status})</div>
              <div><strong>as_of:</strong> {formatUtc(drawerTc.as_of)}</div>
              <div><strong>Hash:</strong> <code>{drawerTc.output_hash.slice(0, 16)}...</code></div>
              <div style={{ marginTop: 8, fontWeight: 600 }}>Outputs:</div>
              <pre style={{ ...preStyle, maxHeight: 360, overflow: "auto" }}>
                {JSON.stringify(drawerTc.outputs, null, 2)}
              </pre>
            </div>
          )}
        </aside>
      )}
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
  padding: "6px 12px",
  cursor: "pointer",
  fontSize: 12,
};

const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12 };
const thStyle: React.CSSProperties = { textAlign: "left", padding: "6px 8px", borderBottom: "1px solid #334155", color: "#94a3b8" };
const tdStyle: React.CSSProperties = { padding: "6px 8px", borderBottom: "1px solid #1e293b", verticalAlign: "top" };

const tcPillStyle: React.CSSProperties = {
  background: "#1e293b",
  color: "#7dd3fc",
  border: "1px solid #334155",
  borderRadius: 4,
  padding: "2px 6px",
  marginRight: 4,
  cursor: "pointer",
  fontSize: 11,
};

const tokenBtnStyle: React.CSSProperties = {
  background: "rgba(56, 189, 248, 0.16)",
  color: "#7dd3fc",
  border: "1px solid rgba(56, 189, 248, 0.4)",
  borderRadius: 4,
  padding: "0 4px",
  cursor: "pointer",
  fontFamily: "monospace",
  fontSize: 12,
};

const briefBoxStyle: React.CSSProperties = {
  whiteSpace: "pre-wrap",
  fontFamily: "monospace",
  fontSize: 12,
  lineHeight: 1.6,
  background: "#020617",
  padding: 12,
  borderRadius: 6,
  border: "1px solid #1e293b",
};

const preStyle: React.CSSProperties = {
  whiteSpace: "pre-wrap",
  fontFamily: "monospace",
  fontSize: 12,
  background: "#020617",
  padding: 10,
  borderRadius: 6,
  margin: 0,
};

const errorStyle: React.CSSProperties = {
  marginTop: 8,
  padding: 8,
  borderRadius: 6,
  background: "rgba(239, 68, 68, 0.18)",
  border: "1px solid #ef4444",
  color: "#fecaca",
  fontSize: 12,
};
