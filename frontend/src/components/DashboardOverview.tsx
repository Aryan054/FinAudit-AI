import { ArrowRight, ShieldAlert, Sparkles, UploadCloud } from "lucide-react";
import type { ActiveTab, DashboardOverview as OverviewType } from "../types";
import { ChartRenderer } from "./ChartRenderer";

interface Props {
  overview: OverviewType | null;
  seeding: boolean;
  onSeedDemo: () => void;
  onNavigate: (tab: ActiveTab, documentId?: string) => void;
}

export function DashboardOverview({ overview, seeding, onSeedDemo, onNavigate }: Props) {
  const severityList = overview?.findings_by_severity ?? [];
  const topActions = overview?.top_risk_actions ?? [];

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Audit Overview & Risk Summary</h1>
          <p className="page-subtitle">
            Financial exposure, severity breakdown, required auditor actions, spending trends, and invoice health.
          </p>
        </div>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <button className="btn" onClick={() => onNavigate("documents")}>
            <UploadCloud size={15} />
            Upload Documents
          </button>
          <button className="btn btn-primary" onClick={onSeedDemo} disabled={seeding}>
            <Sparkles size={15} />
            {seeding ? "Running LangGraph Batch..." : "Load Sample B2B Audit Batch"}
          </button>
        </div>
      </div>

      <div className="kpi-grid">
        <div className="card">
          <div className="kpi-label">Total / Approved / Rejected</div>
          <div className="kpi-value">
            {overview?.total_documents ?? 0}{" "}
            <span style={{ fontSize: 14, color: "#34d399" }}>
              ({overview?.approved_documents ?? 0}✓
            </span>{" "}
            <span style={{ fontSize: 14, color: "#fb7185" }}>
              / {overview?.rejected_documents ?? 0}✕)
            </span>
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Pending HITL Review</div>
          <div className="kpi-value" style={{ color: "#fbbf24" }}>
            {overview?.pending_review ?? 0}
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Overdue Invoices ({overview?.overdue_count ?? 0})</div>
          <div className="kpi-value" style={{ color: "#fb923c" }}>
            ₹{Number(overview?.overdue_value ?? 0).toLocaleString("en-IN")}
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Audited Value (INR)</div>
          <div className="kpi-value">
            ₹{Number(overview?.total_audited_value ?? 0).toLocaleString("en-IN")}
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Value at Risk ({overview?.unresolved_findings_count ?? 0} Open)</div>
          <div className="kpi-value" style={{ color: "#fb7185" }}>
            ₹{Number(overview?.total_exposure_value ?? 0).toLocaleString("en-IN")}
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Tax Discrepancy Flagged</div>
          <div className="kpi-value" style={{ color: "#fb7185" }}>
            ₹{Number(overview?.total_tax_discrepancy ?? 0).toLocaleString("en-IN")}
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Avg Extraction Confidence</div>
          <div className="kpi-value" style={{ color: "#34d399" }}>
            {((overview?.avg_confidence ?? 0) * 100).toFixed(1)}%
          </div>
        </div>
      </div>

      {(severityList.length > 0 || topActions.length > 0) && (
        <div className="card" style={{ marginBottom: 20 }}>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              flexWrap: "wrap",
              gap: 10,
              marginBottom: 14,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <ShieldAlert size={18} color="#fb7185" />
              <strong>Risk Summary & Priority Auditor Actions</strong>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <button className="btn" onClick={() => onNavigate("findings")}>
                View All Findings <ArrowRight size={14} />
              </button>
              {(overview?.pending_review ?? 0) > 0 && (
                <button className="btn btn-primary" onClick={() => onNavigate("review")}>
                  Open Review Queue ({overview?.pending_review})
                </button>
              )}
            </div>
          </div>

          {severityList.length > 0 && (
            <div className="kpi-grid" style={{ marginBottom: 16 }}>
              {severityList.map((sev) => (
                <div
                  key={sev.severity}
                  style={{
                    background: "var(--bg-elevated)",
                    border: "1px solid var(--border-subtle)",
                    borderRadius: 12,
                    padding: 14,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <span className={`badge badge-${sev.severity}`}>{sev.severity}</span>
                    <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      {sev.unresolved_count} open / {sev.count} total
                    </span>
                  </div>
                  <div style={{ fontSize: 20, fontWeight: 700, marginTop: 8 }}>
                    ₹{Number(sev.financial_impact).toLocaleString("en-IN")}
                  </div>
                  <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4, lineHeight: 1.4 }}>
                    {sev.action_required}
                  </div>
                </div>
              ))}
            </div>
          )}

          {topActions.length > 0 && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Document / Vendor</th>
                    <th>Severity</th>
                    <th>Financial Value</th>
                    <th>Action Required</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {topActions.map((item) => (
                    <tr key={item.finding_id}>
                      <td>
                        <div style={{ fontWeight: 600 }}>{item.vendor_name}</div>
                        <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                          {item.invoice_number} • {item.rule_code}
                        </div>
                      </td>
                      <td>
                        <span className={`badge badge-${item.severity}`}>{item.severity}</span>
                      </td>
                      <td style={{ fontWeight: 700, color: "#fb7185" }}>
                        ₹{Number(item.financial_impact).toLocaleString("en-IN")}
                      </td>
                      <td style={{ fontSize: 13 }}>{item.action_required}</td>
                      <td style={{ textAlign: "right" }}>
                        <button
                          className="btn"
                          style={{ padding: "6px 12px" }}
                          onClick={() =>
                            onNavigate(
                              item.document_status === "needs_review" ? "review" : "findings",
                              item.document_id
                            )
                          }
                        >
                          {item.document_status === "needs_review" ? "Review" : "Inspect"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      <div className="grid-2" style={{ marginBottom: 20 }}>
        <ChartRenderer
          chart={{
            type: "line",
            title: "Monthly Invoice Spending (INR)",
            x_key: "month",
            y_key: "total_amount",
            data: overview?.monthly_spending ?? [],
          }}
        />
        <ChartRenderer
          chart={{
            type: "bar",
            title: "Spend Volume by Vendor",
            x_key: "vendor",
            y_key: "total_amount",
            data: overview?.vendor_breakdown ?? [],
          }}
        />
      </div>

      <ChartRenderer
        chart={{
          type: "pie",
          title: "Document Audit Status Breakdown",
          x_key: "status",
          y_key: "count",
          data: overview?.status_breakdown ?? [],
        }}
      />
    </div>
  );
}
