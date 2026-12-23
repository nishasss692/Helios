import { useState } from "react";
import { decidePlan } from "../lib/api";
import { formatUtc, riskColorAndLabel } from "../lib/helpers";
import type { AcceptedRisk, PlanDiffResult, PlanRecord } from "../types";

interface PlanApprovalViewProps {
  plan: PlanRecord;
  diffVsPrior?: PlanDiffResult;
  acceptedRisks: AcceptedRisk[];
}

export function PlanApprovalView({
  plan,
  diffVsPrior,
  acceptedRisks,
}: PlanApprovalViewProps) {
  const [acknowledgedIds, setAcknowledgedIds] = useState<Record<string, boolean>>({});
  const [approver, setApprover] = useState("operator-1");
  const [comment, setComment] = useState("");
  // Security: token is kept strictly in React component memory, never localStorage or URL.
  const [token, setToken] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const effectiveRisks = acceptedRisks.length > 0 ? acceptedRisks : (plan.plan_json.accepted_risks ?? []);
  const allAcknowledged = effectiveRisks.every((r) => Boolean(acknowledgedIds[r.id]));
  const resolvedDiff =
    diffVsPrior && "result" in diffVsPrior
      ? (diffVsPrior as unknown as { result: PlanDiffResult }).result
      : diffVsPrior;
  const changedJobs = resolvedDiff?.changed_jobs ?? [];

  const toggleRisk = (id: string) => {
    setAcknowledgedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const handleDecision = async (decision: "approve" | "reject") => {
    setError(null);
    setStatusMessage(null);
    if (decision === "approve" && !allAcknowledged) {
      setError("Every accepted risk must be acknowledged before approval.");
      return;
    }
    setSubmitting(true);
    try {
      const ackList = effectiveRisks.filter((r) => acknowledgedIds[r.id]).map((r) => r.id);
      const res = await decidePlan(plan.plan_id, decision, approver, comment, token, ackList);
      setStatusMessage(
        `Plan ${plan.plan_id} -> ${res.status} (acknowledged_risk_ids: ${res.acknowledged_risk_ids.length})`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section aria-label="Plan and Approval">
      <div
        role="note"
        style={{
          padding: 10,
          borderRadius: 8,
          background: "rgba(56, 189, 248, 0.12)",
          border: "1px solid #0284c7",
          color: "#bae6fd",
          fontSize: 13,
          marginBottom: 12,
        }}
      >
        <strong>Governance invariant:</strong> Agents cannot approve plans (no approve tool exists, and agents never see{" "}
        <code>HELIOS_APPROVER_TOKEN</code>). The approver token below is held in memory only.
      </div>

      {/* Plan Windows */}
      <div style={panelStyle}>
        <h3 style={h3Style}>Plan Windows — {plan.plan_id} (status: {plan.status})</h3>
        <div style={{ overflowX: "auto" }}>
          <table style={tableStyle}>
            <thead>
              <tr>
                <th style={thStyle}>Job</th>
                <th style={thStyle}>Action</th>
                <th style={thStyle}>Window</th>
                <th style={thStyle}>Loss Prob</th>
                <th style={thStyle}>Risk Value</th>
              </tr>
            </thead>
            <tbody>
              {(plan.plan_json.schedule_plan.assignments ?? []).map((a) => {
                const vis = riskColorAndLabel(a.loss_prob ?? 0);
                return (
                  <tr key={a.job_id}>
                    <td style={tdStyle}><strong>{a.job_id}</strong></td>
                    <td style={tdStyle}>{a.action}{a.high_risk_fallback ? " [HIGH-RISK FALLBACK]" : ""}</td>
                    <td style={tdStyle}>{formatUtc(a.window_start)} .. {formatUtc(a.window_end)}</td>
                    <td style={{ ...tdStyle, color: vis.color }}>{vis.icon} {a.loss_prob?.toFixed(4) ?? "n/a"}</td>
                    <td style={tdStyle}>{a.risk_value?.toFixed(4) ?? "n/a"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Plan Diff */}
      <div style={panelStyle}>
        <h3 style={h3Style}>Diff Against Previous Plan</h3>
        {!resolvedDiff ? (
          <div style={{ fontSize: 13, color: "#94a3b8" }}>No prior plan to diff against at this clock.</div>
        ) : (
          <div style={{ fontSize: 13 }}>
            <div style={{ marginBottom: 6 }}>
              Comparing <code>{resolvedDiff.plan_id}</code> vs <code>{resolvedDiff.against}</code>
            </div>
            {changedJobs.length === 0 ? (
              <div style={{ color: "#94a3b8" }}>No window or loss changes.</div>
            ) : (
              <ul style={{ margin: 0, paddingLeft: 18 }}>
                {changedJobs.map((c) => (
                  <li key={c.job_id}>
                    <strong>{c.job_id}</strong>: window {formatUtc(c.before.window_start)} →{" "}
                    {formatUtc(c.after.window_start)}, loss{" "}
                    {c.before.loss_prob != null ? c.before.loss_prob.toFixed(4) : "n/a"} →{" "}
                    {c.after.loss_prob != null ? c.after.loss_prob.toFixed(4) : "n/a"}
                  </li>
                ))}
              </ul>
            )}
            {(resolvedDiff.added_jobs?.length > 0 ||
              resolvedDiff.removed_jobs?.length > 0 ||
              resolvedDiff.newly_infeasible?.length > 0) && (
              <div style={{ marginTop: 6, color: "#cbd5e1", fontSize: 12 }}>
                Added: {resolvedDiff.added_jobs?.join(", ") || "none"} · Removed:{" "}
                {resolvedDiff.removed_jobs?.join(", ") || "none"} · Newly infeasible:{" "}
                {resolvedDiff.newly_infeasible?.join(", ") || "none"}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Accepted Risks & Approval Gate */}
      <div style={panelStyle}>
        <h3 style={h3Style}>Accepted Risks & Human Approval</h3>
        {effectiveRisks.length === 0 ? (
          <div style={{ fontSize: 13, color: "#94a3b8", marginBottom: 12 }}>
            No unavoidable accepted risks on this plan.
          </div>
        ) : (
          <div style={{ marginBottom: 12 }}>
            {effectiveRisks.map((r) => (
              <label
                key={r.id}
                style={{
                  display: "flex",
                  gap: 8,
                  alignItems: "center",
                  padding: 8,
                  borderRadius: 6,
                  border: "1px solid #f59e0b",
                  background: "rgba(245, 158, 11, 0.12)",
                  marginBottom: 6,
                  fontSize: 13,
                  cursor: "pointer",
                }}
              >
                <input
                  type="checkbox"
                  checked={Boolean(acknowledgedIds[r.id])}
                  onChange={() => toggleRisk(r.id)}
                />
                <span>
                  Acknowledge <code>{r.id}</code>: <strong>{r.job_id}</strong> @ <code>{r.scenario}</code>{" "}
                  (min loss_frac={r.loss_fraction_min}, ceiling={r.ceiling}, extension_needed={r.extension_hours_needed}h)
                </span>
              </label>
            ))}
          </div>
        )}

        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 10, marginBottom: 12 }}>
          <label style={labelStyle}>
            Approver
            <input type="text" value={approver} onChange={(e) => setApprover(e.target.value)} style={inputStyle} />
          </label>
          <label style={labelStyle}>
            Approver Token (memory only)
            <input
              type="password"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="Enter HELIOS_APPROVER_TOKEN"
              autoComplete="off"
              style={inputStyle}
            />
          </label>
          <label style={labelStyle}>
            Comment
            <input type="text" value={comment} onChange={(e) => setComment(e.target.value)} style={inputStyle} />
          </label>
        </div>

        <div style={{ display: "flex", gap: 10 }}>
          <button
            type="button"
            onClick={() => handleDecision("approve")}
            disabled={submitting || !allAcknowledged}
            style={{ ...btnStyle, borderColor: "#22c55e", color: "#86efac" }}
          >
            Approve Plan
          </button>
          <button
            type="button"
            onClick={() => handleDecision("reject")}
            disabled={submitting}
            style={{ ...btnStyle, borderColor: "#ef4444", color: "#fca5a5" }}
          >
            Reject Plan
          </button>
        </div>

        {statusMessage && <div style={{ marginTop: 10, color: "#86efac", fontSize: 13 }}>{statusMessage}</div>}
        {error && <div role="alert" style={{ marginTop: 10, color: "#fca5a5", fontSize: 13 }}>{error}</div>}
      </div>
    </section>
  );
}

const panelStyle: React.CSSProperties = {
  background: "#0f172a",
  border: "1px solid #1e293b",
  borderRadius: 8,
  padding: 14,
  marginBottom: 12,
};
const h3Style: React.CSSProperties = { margin: "0 0 10px 0", fontSize: 15, color: "#f8fafc" };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12 };
const thStyle: React.CSSProperties = { textAlign: "left", padding: "6px 8px", borderBottom: "1px solid #334155", color: "#94a3b8" };
const tdStyle: React.CSSProperties = { padding: "6px 8px", borderBottom: "1px solid #1e293b" };
const labelStyle: React.CSSProperties = { display: "flex", flexDirection: "column", gap: 4, fontSize: 12, color: "#cbd5e1" };
const inputStyle: React.CSSProperties = {
  background: "#020617",
  color: "#f8fafc",
  border: "1px solid #334155",
  borderRadius: 6,
  padding: "6px 8px",
  fontSize: 13,
};
const btnStyle: React.CSSProperties = {
  background: "#020617",
  border: "1px solid #334155",
  borderRadius: 6,
  padding: "7px 14px",
  cursor: "pointer",
  fontSize: 13,
  fontWeight: 600,
};
