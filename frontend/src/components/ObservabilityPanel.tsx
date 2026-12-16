import type { ObservabilitySummary } from "../types";

export function ObservabilityPanel({ summary }: { summary: ObservabilitySummary | null }) {
  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">LLM Observability & Langfuse Tracing</h1>
          <p className="page-subtitle">
            Production monitoring for token usage, per-agent latency, and LangGraph step execution traces.
          </p>
        </div>
      </div>

      <div className="kpi-grid">
        <div className="card">
          <div className="kpi-label">Langfuse SDK Status</div>
          <div className="kpi-value" style={{ fontSize: 20 }}>
            {summary?.langfuse_configured ? "Connected" : "Local Telemetry Active"}
          </div>
          <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
            {summary?.langfuse_host}
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Total Traced Runs</div>
          <div className="kpi-value">{summary?.total_traces ?? 0}</div>
        </div>
        <div className="card">
          <div className="kpi-label">Total Tokens Logged</div>
          <div className="kpi-value">{summary?.total_tokens ?? 0}</div>
        </div>
        <div className="card">
          <div className="kpi-label">Avg Step Latency</div>
          <div className="kpi-value">{summary?.avg_latency_ms ?? 0} ms</div>
        </div>
        <div className="card">
          <div className="kpi-label">Failed Steps</div>
          <div
            className="kpi-value"
            style={{ color: (summary?.failed_steps ?? 0) > 0 ? "#fb7185" : "#34d399" }}
          >
            {summary?.failed_steps ?? 0}
          </div>
        </div>
      </div>

      <div className="card table-wrap">
        <table>
          <thead>
            <tr>
              <th>Trace ID</th>
              <th>Workflow</th>
              <th>Agent Step</th>
              <th>Model</th>
              <th>Tokens</th>
              <th>Latency</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {(summary?.recent_metrics || []).map((m) => (
              <tr key={m.id}>
                <td style={{ fontFamily: "monospace", fontSize: 12 }}>{m.trace_id}</td>
                <td>{m.workflow}</td>
                <td>{m.agent_step}</td>
                <td>{m.model_name}</td>
                <td>{m.total_tokens}</td>
                <td>{m.latency_ms} ms</td>
                <td>
                  <span className="badge badge-approved">{m.status}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

