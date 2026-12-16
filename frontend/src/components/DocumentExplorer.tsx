import { useState } from "react";
import type { DocumentOut } from "../types";

export function DocumentExplorer({ documents }: { documents: DocumentOut[] }) {
  const [selected, setSelected] = useState<DocumentOut | null>(null);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Financial Ledger & Extracted Documents</h1>
          <p className="page-subtitle">
            Strict Pydantic JSON extractions, GST breakdowns, line items, and audit trails stored in PostgreSQL.
          </p>
        </div>
      </div>

      <div className="card table-wrap">
        <table>
          <thead>
            <tr>
              <th>Vendor</th>
              <th>Invoice #</th>
              <th>Type</th>
              <th>Date</th>
              <th>Payment</th>
              <th>Subtotal</th>
              <th>Tax</th>
              <th>Total</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {documents.map((doc) => (
              <tr
                key={doc.id}
                onClick={() => setSelected(doc)}
                style={{ cursor: "pointer" }}
              >
                <td style={{ fontWeight: 600 }}>{doc.vendor?.name || "Unknown"}</td>
                <td>{doc.invoice_number || "—"}</td>
                <td>{doc.document_type}</td>
                <td>{doc.invoice_date || "—"}</td>
                <td>{doc.payment_status}</td>
                <td>₹{Number(doc.subtotal).toLocaleString("en-IN")}</td>
                <td>₹{Number(doc.total_tax).toLocaleString("en-IN")}</td>
                <td style={{ fontWeight: 700 }}>₹{Number(doc.total_amount).toLocaleString("en-IN")}</td>
                <td>
                  <span className={`badge badge-${doc.status}`}>{doc.status}</span>
                </td>
              </tr>
            ))}
            {documents.length === 0 && (
              <tr>
                <td colSpan={9} style={{ textAlign: "center", color: "var(--text-secondary)", padding: 30 }}>
                  No documents ingested yet. Upload files or seed the sample B2B batch from Overview.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {selected && (
        <div className="card" style={{ marginTop: 20 }}>
          <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 12 }}>
            <strong>Extracted Structured JSON — {selected.filename}</strong>
            <button className="btn" onClick={() => setSelected(null)}>
              Close
            </button>
          </div>
          <div className="code-block">{JSON.stringify(selected.extracted_json, null, 2)}</div>
        </div>
      )}
    </div>
  );
}

