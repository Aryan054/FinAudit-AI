import { useMemo, useState } from "react";
import { ArrowRight, ShieldAlert } from "lucide-react";
import type { ActiveTab, AuditFindingItem } from "../types";

interface Props {
  findings: AuditFindingItem[];
  onNavigate: (tab: ActiveTab, documentId?: string) => void;
}

export function AuditFindingsPanel({ findings, onNavigate }: Props) {
  const [severityFilter, setSeverityFilter] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<"unresolved" | "all" | "resolved">("unresolved");

  const filtered = useMemo(() => {
    return findings.filter((f) => {
      if (severityFilter !== "all" && f.severity !== severityFilter) return false;
      if (statusFilter === "unresolved" && f.resolved) return false;
      if (statusFilter === "resolved" && !f.resolved) return false;
      return true;
    });
  }, [findings, severityFilter, statusFilter]);

  const metrics = useMemo(() => {
    const unresolved = findings.filter((f) => !f.resolved);
    const resolved = findings.filter((f) => f.resolved);
    const criticalHigh = unresolved.filter(
      (f) => f.severity === "critical" || f.severity === "high"
    );

    const uniqueDocExposure = (items: AuditFindingItem[]) => {
      const map = new Map<string, number>();
      for (const item of items) {
        const exp = Math.max(Number(item.document_amount || 0), Number(item.financial_impact || 0));
        if (exp > (map.get(item.document_id) ?? 0)) {
          map.set(item.document_id, exp);
        }
      }
      let total = 0;
      map.forEach((v) => {
        total += v;
      });
      return total;
    };

    const sumDirectImpact = (items: AuditFindingItem[]) =>
      items.reduce((acc, item) => acc + Number(item.financial_impact || 0), 0);

    return {
      unresolvedCount: unresolved.length,
      unresolvedDirectValue: sumDirectImpact(unresolved),
      documentValueAtRisk: uniqueDocExposure(unresolved),
      criticalHighCount: criticalHigh.length,
      criticalHighValue: sumDirectImpact(criticalHigh),
      resolvedCount: resolved.length,
      resolvedValue: sumDirectImpact(resolved),
    };
  }, [findings]);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Audit Findings — Errors, Anomalies & Duplicates</h1>
          <p className="page-subtitle">
            Every flagged rule with exact financial value at risk, severity level, and recommended auditor action.
          </p>
        </div>
        <button className="btn btn-primary" onClick={() => onNavigate("review")}>
          Open Review Queue <ArrowRight size={14} />
        </button>
      </div>

      <div className="kpi-grid">
        <div className="card">
          <div className="kpi-label">Document Exposure at Risk ({metrics.unresolvedCount} Open)</div>
          <div className="kpi-value" style={{ color: "#fb7185" }}>
            ₹{metrics.documentValueAtRisk.toLocaleString("en-IN")}
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Direct Discrepancy & Impact Sum</div>
          <div className="kpi-value" style={{ color: "#fb923c" }}>
            ₹{metrics.unresolvedDirectValue.toLocaleString("en-IN")}
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Critical / High Severity ({metrics.criticalHighCount})</div>
          <div className="kpi-value" style={{ color: "#fbbf24" }}>
            ₹{metrics.criticalHighValue.toLocaleString("en-IN")}
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Resolved / Cleared Findings ({metrics.resolvedCount})</div>
          <div className="kpi-value" style={{ color: "#34d399" }}>
            ₹{metrics.resolvedValue.toLocaleString("en-IN")}
          </div>
        </div>
      </div>

      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginBottom: 14 }}>
        <select
          className="input"
          style={{ width: 180 }}
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as "unresolved" | "all" | "resolved")}
        >
          <option value="unresolved">Open Findings Only</option>
          <option value="all">All Findings ({findings.length})</option>
          <option value="resolved">Resolved Only</option>
        </select>
        <select
          className="input"
          style={{ width: 180 }}
          value={severityFilter}
          onChange={(e) => setSeverityFilter(e.target.value)}
        >
          <option value="all">All Severities</option>
          <option value="critical">Critical</option>
          <option value="high">High</option>
          <option value="medium">Medium</option>
          <option value="low">Low</option>
        </select>
      </div>

      <div className="card table-wrap">
        <table>
          <thead>
            <tr>
              <th>Document / Vendor</th>
              <th>Rule & Finding</th>
              <th>Severity</th>
              <th>Financial Value</th>
              <th>Action Required</th>
              <th>Status</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((item) => (
              <tr key={item.id}>
                <td>
                  <div style={{ fontWeight: 600 }}>{item.vendor_name || "Unidentified Vendor"}</div>
                  <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                    {item.invoice_number || item.filename} • Doc Total: ₹
                    {Number(item.document_amount || 0).toLocaleString("en-IN")}
                  </div>
                </td>
                <td style={{ maxWidth: 320 }}>
                  <div style={{ fontFamily: "monospace", fontSize: 12, fontWeight: 700, color: "#c4b5fd" }}>
                    {item.rule_code}
                  </div>
                  <div style={{ fontSize: 13, marginTop: 2 }}>{item.message}</div>
                </td>
                <td>
                  <span className={`badge badge-${item.severity}`}>{item.severity}</span>
                </td>
                <td style={{ fontWeight: 700, color: item.resolved ? "#34d399" : "#fb7185" }}>
                  ₹{Number(item.financial_impact || 0).toLocaleString("en-IN")}
                </td>
                <td style={{ maxWidth: 300, fontSize: 13 }}>{item.action_required}</td>
                <td>
                  <span className={`badge ${item.resolved ? "badge-approved" : `badge-${item.document_status}`}`}>
                    {item.resolved ? "resolved" : item.document_status}
                  </span>
                </td>
                <td style={{ textAlign: "right" }}>
                  {item.document_status === "needs_review" ? (
                    <button
                      className="btn btn-primary"
                      style={{ padding: "6px 12px" }}
                      onClick={() => onNavigate("review", item.document_id)}
                    >
                      <ShieldAlert size={13} /> Review
                    </button>
                  ) : (
                    <button
                      className="btn"
                      style={{ padding: "6px 12px" }}
                      onClick={() => onNavigate("documents")}
                    >
                      Inspect Doc
                    </button>
                  )}
                </td>
              </tr>
            ))}
            {filtered.length === 0 && (
              <tr>
                <td colSpan={7} style={{ textAlign: "center", padding: 30, color: "var(--text-secondary)" }}>
                  No audit findings match the selected filters.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
