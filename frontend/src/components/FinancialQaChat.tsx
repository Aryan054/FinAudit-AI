import { useState } from "react";
import { Send } from "lucide-react";
import { api } from "../api/client";
import type { QAResponse } from "../types";
import { ChartRenderer } from "./ChartRenderer";

const SAMPLE_QUESTIONS = [
  "Which vendor had the highest tax discrepancy in Q3?",
  "Summarize overdue invoices over ₹50,000.",
  "Show total spend and tax by vendor.",
  "Summarize all flagged audit findings by rule.",
];

export function FinancialQaChat() {
  const [question, setQuestion] = useState(SAMPLE_QUESTIONS[0]);
  const [loading, setLoading] = useState(false);
  const [response, setResponse] = useState<QAResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const ask = async (qText?: string) => {
    const query = (qText ?? question).trim();
    if (!query) return;
    setQuestion(query);
    setLoading(true);
    setError(null);
    try {
      const res = await api.askQuestion(query);
      setResponse(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Query failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Natural Language SQL & Financial Q&A Agent</h1>
          <p className="page-subtitle">
            Combines pgvector semantic search over invoice notes with validated Read-Only PostgreSQL queries and charts.
          </p>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 20 }}>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
          {SAMPLE_QUESTIONS.map((q) => (
            <button key={q} className="btn" onClick={() => ask(q)} style={{ fontSize: 12 }}>
              {q}
            </button>
          ))}
        </div>

        <div style={{ display: "flex", gap: 10 }}>
          <input
            className="input"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && ask()}
            placeholder="Ask an audit question..."
          />
          <button className="btn btn-primary" onClick={() => ask()} disabled={loading}>
            <Send size={15} /> {loading ? "Querying..." : "Ask Agent"}
          </button>
        </div>
        {error && <div style={{ color: "#fb7185", marginTop: 10, fontSize: 13 }}>{error}</div>}
      </div>

      {response && (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="card">
            <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 6 }}>
              Grounded Answer • Latency: {response.latency_ms}ms • Tokens: {response.token_usage} • Trace:{" "}
              <code>{response.trace_id}</code>
            </div>
            <div style={{ fontSize: 15, lineHeight: 1.6 }}>{response.answer}</div>
          </div>

          {response.chart && <ChartRenderer chart={response.chart} />}

          <div className="grid-2">
            <div className="card">
              <div style={{ fontWeight: 600, marginBottom: 10, fontSize: 14 }}>
                Validated Read-Only SQL
              </div>
              <div className="code-block">{response.sql_query}</div>
            </div>

            <div className="card">
              <div style={{ fontWeight: 600, marginBottom: 10, fontSize: 14 }}>
                pgvector Semantic Note Matches ({response.semantic_matches.length})
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {response.semantic_matches.map((m) => (
                  <div
                    key={m.document_id}
                    style={{
                      padding: 10,
                      borderRadius: 8,
                      background: "#0d1428",
                      border: "1px solid var(--border-subtle)",
                      fontSize: 12,
                    }}
                  >
                    <div style={{ fontWeight: 600, color: "#67e8f9" }}>
                      {m.vendor_name || "Vendor"} ({m.invoice_number || m.document_id}) • sim{" "}
                      {m.similarity.toFixed(3)}
                    </div>
                    <div style={{ color: "var(--text-secondary)", marginTop: 4 }}>{m.chunk_text}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

