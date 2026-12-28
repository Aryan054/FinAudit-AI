import { Download, FileSpreadsheet, FileText, Printer } from "lucide-react";
import type {
  AuditFindingItem,
  DashboardOverview,
  DocumentOut,
  VendorAnalyticsItem,
} from "../types";

interface Props {
  overview: DashboardOverview | null;
  documents: DocumentOut[];
  findings: AuditFindingItem[];
  vendors: VendorAnalyticsItem[];
}

function escapeCsvCell(value: unknown): string {
  const str = value === null || value === undefined ? "" : String(value);
  if (/[",\n\r]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

function downloadBlob(filename: string, content: string, mimeType: string) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

function toCsv(headers: string[], rows: unknown[][]): string {
  const lines = [headers.map(escapeCsvCell).join(",")];
  for (const row of rows) {
    lines.push(row.map(escapeCsvCell).join(","));
  }
  // UTF-8 BOM ensures Excel renders ₹ cleanly on Windows
  return "\uFEFF" + lines.join("\r\n");
}

export function ReportsPanel({ overview, documents, findings, vendors }: Props) {
  const todayStamp = new Date().toISOString().slice(0, 10);

  const exportFindingsCsv = () => {
    const csv = toCsv(
      [
        "Finding ID",
        "Vendor",
        "GSTIN",
        "Invoice #",
        "Filename",
        "Rule Code",
        "Severity",
        "Financial Impact (INR)",
        "Document Amount (INR)",
        "Action Required",
        "Document Status",
        "Resolved",
        "Message",
      ],
      findings.map((f) => [
        f.id,
        f.vendor_name || "Unidentified Vendor",
        f.vendor_gstin || "",
        f.invoice_number || "",
        f.filename,
        f.rule_code,
        f.severity,
        f.financial_impact,
        f.document_amount,
        f.action_required,
        f.document_status,
        f.resolved ? "Yes" : "No",
        f.message,
      ])
    );
    downloadBlob(`finaudit-findings-${todayStamp}.csv`, csv, "text/csv;charset=utf-8;");
  };

  const exportDocumentsCsv = () => {
    const csv = toCsv(
      [
        "Document ID",
        "Filename",
        "Type",
        "Vendor",
        "GSTIN",
        "Invoice #",
        "Invoice Date",
        "Due Date",
        "Payment Status",
        "Subtotal (INR)",
        "Total Tax (INR)",
        "Total Amount (INR)",
        "Tax Discrepancy (INR)",
        "Confidence",
        "Audit Status",
        "Findings Count",
      ],
      documents.map((d) => [
        d.id,
        d.filename,
        d.document_type,
        d.vendor?.name || "",
        d.vendor?.gstin || "",
        d.invoice_number || "",
        d.invoice_date || "",
        d.due_date || "",
        d.payment_status,
        d.subtotal,
        d.total_tax,
        d.total_amount,
        d.tax_discrepancy,
        `${(Number(d.confidence_score || 0) * 100).toFixed(1)}%`,
        d.status,
        d.audit_findings.length,
      ])
    );
    downloadBlob(`finaudit-documents-ledger-${todayStamp}.csv`, csv, "text/csv;charset=utf-8;");
  };

  const exportVendorsCsv = () => {
    const csv = toCsv(
      [
        "Vendor ID",
        "Vendor Name",
        "GSTIN",
        "Invoices",
        "Duplicates Excluded",
        "Total Spend (INR)",
        "Overdue Count",
        "Overdue Value (INR)",
        "Tax Discrepancy (INR)",
        "Risk Exposure (INR)",
        "Highest Severity",
        "Findings Count",
        "Recommended Action",
      ],
      vendors.map((v) => [
        v.vendor_id,
        v.vendor_name,
        v.gstin || "",
        v.invoice_count,
        v.duplicate_count ?? 0,
        v.total_spend,
        v.overdue_count,
        v.overdue_value,
        v.total_tax_discrepancy,
        v.risk_exposure_value ?? 0,
        v.highest_severity || "none",
        v.audit_findings_count,
        v.recommended_action || "No open action required",
      ])
    );
    downloadBlob(`finaudit-vendor-risk-${todayStamp}.csv`, csv, "text/csv;charset=utf-8;");
  };

  const exportFullAuditJson = () => {
    const payload = {
      generated_at: new Date().toISOString(),
      overview,
      findings,
      vendors,
      documents_count: documents.length,
    };
    downloadBlob(
      `finaudit-executive-summary-${todayStamp}.json`,
      JSON.stringify(payload, null, 2),
      "application/json"
    );
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Audit Reports & Exports</h1>
          <p className="page-subtitle">
            Download audit-ready CSV spreadsheets and JSON summaries covering financial exposure, discrepancies, and vendor risk.
          </p>
        </div>
        <button className="btn" onClick={() => window.print()}>
          <Printer size={15} /> Print / Save PDF
        </button>
      </div>

      <div className="kpi-grid">
        <div className="card">
          <div className="kpi-label">Audited Spend Ready to Export</div>
          <div className="kpi-value">
            ₹{Number(overview?.total_audited_value ?? 0).toLocaleString("en-IN")}
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Open Risk Exposure</div>
          <div className="kpi-value" style={{ color: "#fb7185" }}>
            ₹{Number(overview?.total_exposure_value ?? 0).toLocaleString("en-IN")}
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Tax Discrepancy Sum</div>
          <div className="kpi-value" style={{ color: "#fb923c" }}>
            ₹{Number(overview?.total_tax_discrepancy ?? 0).toLocaleString("en-IN")}
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Records Included</div>
          <div className="kpi-value">
            {documents.length} docs / {findings.length} findings
          </div>
        </div>
      </div>

      <div className="grid-2">
        <div className="card" style={{ display: "flex", flexDirection: "column", justifyContent: "space-between", gap: 14 }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
              <FileSpreadsheet size={18} color="#fb7185" />
              <strong>Audit Findings & Exposure Report (CSV)</strong>
            </div>
            <p style={{ margin: 0, fontSize: 13, color: "var(--text-secondary)", lineHeight: 1.5 }}>
              Lists every discrepancy, duplicate, GSTIN gap, and price spike with financial impact in INR, severity, and concrete action required.
            </p>
          </div>
          <button className="btn btn-primary" onClick={exportFindingsCsv}>
            <Download size={15} /> Download Findings CSV ({findings.length} rows)
          </button>
        </div>

        <div className="card" style={{ display: "flex", flexDirection: "column", justifyContent: "space-between", gap: 14 }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
              <FileSpreadsheet size={18} color="#34d399" />
              <strong>Financial Document Ledger (CSV)</strong>
            </div>
            <p style={{ margin: 0, fontSize: 13, color: "var(--text-secondary)", lineHeight: 1.5 }}>
              Full register of uploaded bills, invoices, and bank statements with subtotal, tax breakdown, discrepancy, confidence, and audit status.
            </p>
          </div>
          <button className="btn btn-primary" onClick={exportDocumentsCsv}>
            <Download size={15} /> Download Ledger CSV ({documents.length} rows)
          </button>
        </div>

        <div className="card" style={{ display: "flex", flexDirection: "column", justifyContent: "space-between", gap: 14 }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
              <FileSpreadsheet size={18} color="#fbbf24" />
              <strong>Vendor Spend & Risk Summary (CSV)</strong>
            </div>
            <p style={{ margin: 0, fontSize: 13, color: "var(--text-secondary)", lineHeight: 1.5 }}>
              Per-vendor audited spend, duplicate exclusions, overdue balances, tax discrepancy totals, financial exposure, and recommended actions.
            </p>
          </div>
          <button className="btn btn-primary" onClick={exportVendorsCsv}>
            <Download size={15} /> Download Vendor Risk CSV ({vendors.length} rows)
          </button>
        </div>

        <div className="card" style={{ display: "flex", flexDirection: "column", justifyContent: "space-between", gap: 14 }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
              <FileText size={18} color="#a5b4fc" />
              <strong>Executive Audit Package (JSON)</strong>
            </div>
            <p style={{ margin: 0, fontSize: 13, color: "var(--text-secondary)", lineHeight: 1.5 }}>
              Machine-readable snapshot of overview KPIs, risk breakdown by severity, priority actions, findings, and vendor metrics.
            </p>
          </div>
          <button className="btn" onClick={exportFullAuditJson}>
            <Download size={15} /> Download Executive JSON
          </button>
        </div>
      </div>
    </div>
  );
}
