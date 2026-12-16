import { Sparkles } from "lucide-react";
import type { DashboardOverview as OverviewType } from "../types";
import { ChartRenderer } from "./ChartRenderer";

interface Props {
  overview: OverviewType | null;
  seeding: boolean;
  onSeedDemo: () => void;
}

export function DashboardOverview({ overview, seeding, onSeedDemo }: Props) {
  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Autonomous Audit Overview</h1>
          <p className="page-subtitle">
            Real-time multi-agent ingestion, GST/math verification, overdue tracking, and anomaly metrics.
          </p>
        </div>
        <button className="btn btn-primary" onClick={onSeedDemo} disabled={seeding}>
          <Sparkles size={15} />
          {seeding ? "Running LangGraph Batch..." : "Load Sample B2B Audit Batch"}
        </button>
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
