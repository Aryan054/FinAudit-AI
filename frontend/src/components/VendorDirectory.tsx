import { useState } from "react";
import type { VendorAnalyticsItem } from "../types";

export function VendorDirectory({ vendors }: { vendors: VendorAnalyticsItem[] }) {
  const [selected, setSelected] = useState<VendorAnalyticsItem | null>(null);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Vendor Management & Risk Analytics</h1>
          <p className="page-subtitle">
            Historical spend per vendor, invoice volumes, overdue balances, tax discrepancies, and repeat audit findings.
          </p>
        </div>
      </div>

      <div className="card table-wrap">
        <table>
          <thead>
            <tr>
              <th>Vendor</th>
              <th>GSTIN</th>
              <th>Invoices</th>
              <th>Total Spend</th>
              <th>Overdue</th>
              <th>Tax Discrepancy</th>
              <th>Exposure & Risk</th>
              <th>Recommended Action</th>
            </tr>
          </thead>
          <tbody>
            {vendors.map((v) => (
              <tr
                key={v.vendor_id}
                onClick={() => setSelected(v)}
                style={{ cursor: "pointer" }}
              >
                <td style={{ fontWeight: 600 }}>{v.vendor_name}</td>
                <td style={{ fontFamily: "monospace", fontSize: 12 }}>{v.gstin || "—"}</td>
                <td>
                  {v.invoice_count}
                  {(v.duplicate_count ?? 0) > 0 && (
                    <span
                      className="badge badge-critical"
                      style={{ marginLeft: 6 }}
                      title="Unresolved duplicates excluded from total spend"
                    >
                      {v.duplicate_count} dup excluded
                    </span>
                  )}
                </td>
                <td style={{ fontWeight: 700 }}>
                  ₹{Number(v.total_spend).toLocaleString("en-IN")}
                </td>
                <td style={{ color: v.overdue_count > 0 ? "#fb923c" : "var(--text-secondary)" }}>
                  {v.overdue_count} (₹{Number(v.overdue_value).toLocaleString("en-IN")})
                </td>
                <td
                  style={{
                    color: Number(v.total_tax_discrepancy) > 0 ? "#fb7185" : "var(--text-secondary)",
                  }}
                >
                  ₹{Number(v.total_tax_discrepancy).toLocaleString("en-IN")}
                </td>
                <td>
                  <div style={{ fontWeight: 700, color: Number(v.risk_exposure_value || 0) > 0 ? "#fb7185" : "#34d399" }}>
                    ₹{Number(v.risk_exposure_value || 0).toLocaleString("en-IN")}
                  </div>
                  <div style={{ marginTop: 4, display: "flex", gap: 6, alignItems: "center" }}>
                    {v.highest_severity && (
                      <span className={`badge badge-${v.highest_severity}`}>{v.highest_severity}</span>
                    )}
                    <span style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                      {v.audit_findings_count} finding(s)
                    </span>
                  </div>
                </td>
                <td style={{ maxWidth: 260, fontSize: 12, color: "var(--text-secondary)" }}>
                  {v.recommended_action || "No open audit action required."}
                </td>
              </tr>
            ))}
            {vendors.length === 0 && (
              <tr>
                <td colSpan={8} style={{ textAlign: "center", padding: 30, color: "var(--text-secondary)" }}>
                  No vendors recorded yet. Upload invoices or seed the sample batch from Overview.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {selected && (
        <div className="card" style={{ marginTop: 20 }}>
          <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 12 }}>
            <strong>Recent Invoices — {selected.vendor_name}</strong>
            <button className="btn" onClick={() => setSelected(null)}>
              Close
            </button>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Invoice #</th>
                  <th>Date</th>
                  <th>Due Date</th>
                  <th>Payment</th>
                  <th>Amount</th>
                  <th>Findings</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {selected.recent_invoices.map((inv) => (
                  <tr key={inv.document_id}>
                    <td>{inv.invoice_number || "—"}</td>
                    <td>{inv.invoice_date || "—"}</td>
                    <td>{inv.due_date || "—"}</td>
                    <td>{inv.payment_status}</td>
                    <td>₹{Number(inv.total_amount).toLocaleString("en-IN")}</td>
                    <td>{inv.findings_count}</td>
                    <td>
                      <span className={`badge badge-${inv.status}`}>{inv.status}</span>
                      {inv.is_duplicate && (
                        <span className="badge badge-critical" style={{ marginLeft: 6 }}>
                          duplicate
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

