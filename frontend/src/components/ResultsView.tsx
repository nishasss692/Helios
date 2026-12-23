import type { ResultsPayload } from "../types";

interface ResultsViewProps {
  results: ResultsPayload;
}

export function ResultsView({ results }: ResultsViewProps) {
  return (
    <section aria-label="Benchmark Results">
      <div style={panelStyle}>
        <h3 style={h3Style}>Benchmark Results Status</h3>
        <div
          style={{
            padding: 10,
            borderRadius: 6,
            border: `1px solid ${results.has_final_2024 ? "#22c55e" : "#f59e0b"}`,
            background: results.has_final_2024 ? "rgba(34,197,94,0.12)" : "rgba(245,158,11,0.12)",
            color: results.has_final_2024 ? "#86efac" : "#fde68a",
            fontSize: 13,
          }}
        >
          {results.has_final_2024 ? "● " : "▲ "}
          {results.message}
        </div>
      </div>

      <div style={panelStyle}>
        <h3 style={h3Style}>Committed Results Files ({results.files.length})</h3>
        {results.files.length === 0 ? (
          <div style={{ fontSize: 13, color: "#94a3b8" }}>
            No summary files committed under <code>docs/results/</code> yet. Validation numbers below come from TRAIN 2022–2023 only.
          </div>
        ) : (
          results.files.map((f) => (
            <div key={f.filename} style={{ marginBottom: 12 }}>
              <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 4 }}>{f.filename}</div>
              <pre style={preStyle}>
                {typeof f.content === "string" ? f.content : JSON.stringify(f.content, null, 2)}
              </pre>
            </div>
          ))
        )}
      </div>

      <div style={panelStyle}>
        <h3 style={h3Style}>Validation Summary (2022–2023 TRAIN; Protocol v1.4)</h3>
        <table style={tableStyle}>
          <thead>
            <tr>
              <th style={thStyle}>Split</th>
              <th style={thStyle}>HELIOS vs Naive (on_time_utility)</th>
              <th style={thStyle}>Oracle–Naive Gap Captured</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td style={tdStyle}>2022 (hits + clean false alarms)</td>
              <td style={tdStyle}>+37.43 [+3.0, +70.7]</td>
              <td style={tdStyle}>51.1%</td>
            </tr>
            <tr>
              <td style={tdStyle}>2023 (hits + clean false alarms)</td>
              <td style={tdStyle}>+33.96 [+9.9, +57.4]</td>
              <td style={tdStyle}>59.2%</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div style={panelStyle}>
        <h3 style={h3Style}>Known Limitations</h3>
        <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13, lineHeight: 1.6, color: "#cbd5e1" }}>
          {results.limitations.map((lim, i) => (
            <li key={i}>{lim}</li>
          ))}
        </ul>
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
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 13 };
const thStyle: React.CSSProperties = { textAlign: "left", padding: "6px 8px", borderBottom: "1px solid #334155", color: "#94a3b8" };
const tdStyle: React.CSSProperties = { padding: "6px 8px", borderBottom: "1px solid #1e293b" };
const preStyle: React.CSSProperties = {
  whiteSpace: "pre-wrap",
  fontFamily: "monospace",
  fontSize: 12,
  background: "#020617",
  padding: 10,
  borderRadius: 6,
};
