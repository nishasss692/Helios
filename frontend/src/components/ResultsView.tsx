import type { ResultsPayload } from "../types";

interface ResultsViewProps {
  results: ResultsPayload;
}

export function ResultsView({ results }: ResultsViewProps) {
  return (
    <section aria-label="Benchmark Results" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div className="helios-card">
        <h3>Benchmark Results Status</h3>
        <div
          style={{
            padding: "8px 10px",
            borderRadius: 4,
            border: `1px solid ${results.has_final_2024 ? "#22c55e" : "#f59e0b"}`,
            background: "#05080d",
            color: results.has_final_2024 ? "#22c55e" : "#f59e0b",
            fontSize: 12,
            lineHeight: 1.4,
          }}
        >
          {results.has_final_2024 ? "● " : "▲ "}
          {results.message}
        </div>
      </div>

      <div className="helios-card">
        <h3>Committed Results Files ({results.files.length})</h3>
        {results.files.length === 0 ? (
          <div style={{ fontSize: 12, color: "#8b9bb0", lineHeight: 1.45 }}>
            No summary files committed under <code>docs/results/</code> yet. Validation numbers below come from TRAIN 2022–2023 only.
          </div>
        ) : (
          results.files.map((f) => (
            <div key={f.filename} style={{ marginBottom: 8 }}>
              <div style={{ fontWeight: 600, fontSize: 12, marginBottom: 4 }}>{f.filename}</div>
              <pre style={{ whiteSpace: "pre-wrap", fontSize: 11, background: "#05080d", padding: 8, borderRadius: 4, border: "1px solid #1e2d3d" }}>
                {typeof f.content === "string" ? f.content : JSON.stringify(f.content, null, 2)}
              </pre>
            </div>
          ))
        )}
      </div>

      <div className="helios-card">
        <h3>Validation Summary (2022–2023 TRAIN; Protocol v1.4)</h3>
        <table className="helios-table">
          <thead>
            <tr>
              <th>Split</th>
              <th>HELIOS vs Naive (on_time_utility)</th>
              <th>Oracle–Naive Gap</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>2022 (hits + clean false alarms)</td>
              <td className="mono">+37.43 [+3.0, +70.7]</td>
              <td className="mono">51.1%</td>
            </tr>
            <tr>
              <td>2023 (hits + clean false alarms)</td>
              <td className="mono">+33.96 [+9.9, +57.4]</td>
              <td className="mono">59.2%</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div className="helios-card">
        <h3>Known Limitations</h3>
        <ul style={{ margin: 0, paddingLeft: 16, fontSize: 12, lineHeight: 1.55, color: "#e6edf3" }}>
          {results.limitations.map((lim, i) => (
            <li key={i} style={{ marginBottom: 4 }}>{lim}</li>
          ))}
        </ul>
      </div>
    </section>
  );
}
