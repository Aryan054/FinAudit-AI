import { useState } from "react";
import { UploadCloud } from "lucide-react";
import type { DocumentOut } from "../types";
import { UploadBatchPanel } from "./UploadBatchPanel";

interface Props {
  documents: DocumentOut[];
  onUploaded: () => void;
}

export function DocumentExplorer({ documents, onUploaded }: Props) {
  const [selected, setSelected] = useState<DocumentOut | null>(null);
  const [detailView, setDetailView] = useState<"json" | "raw">("json");
  const [showUploader, setShowUploader] = useState(false);
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [typeFilter, setTypeFilter] = useState<string>("all");

  const filteredDocuments = documents.filter((doc) => {
    if (statusFilter !== "all" && doc.status !== statusFilter) return false;
    if (typeFilter !== "all" && doc.document_type !== typeFilter) return false;
    return true;
  });

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Documents — Bills, Invoices & Statements</h1>
          <p className="page-subtitle">
            Upload new batches and inspect extracted GST breakdowns, confidence scores, raw PDF text, and audit trails.
          </p>
        </div>
        <button
          className={`btn ${showUploader ? "" : "btn-primary"}`}
          onClick={() => setShowUploader((prev) => !prev)}
        >
          <UploadCloud size={15} />
          {showUploader ? "Hide Upload Panel" : "Upload Documents"}
        </button>
      </div>

      {showUploader && (
        <div style={{ marginBottom: 20 }}>
          <UploadBatchPanel onUploaded={onUploaded} />
        </div>
      )}

      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginBottom: 14 }}>
        <select
          className="input"
          style={{ width: 180 }}
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
        >
          <option value="all">All Statuses ({documents.length})</option>
          <option value="needs_review">Needs Review</option>
          <option value="approved">Approved</option>
          <option value="rejected">Rejected</option>
          <option value="queued">Queued</option>
          <option value="processing">Processing</option>
        </select>
        <select
          className="input"
          style={{ width: 180 }}
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
        >
          <option value="all">All Document Types</option>
          <option value="invoice">Invoices</option>
          <option value="bank_statement">Bank Statements</option>
          <option value="tax_document">Tax Documents</option>
        </select>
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
              <th>Discrepancy</th>
              <th>Confidence</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {filteredDocuments.map((doc) => {
              const disc = Number(doc.tax_discrepancy || 0);
              const isDuplicate =
                doc.status !== "rejected" &&
                doc.audit_findings.some(
                  (af) =>
                    !af.resolved &&
                    (af.rule_code === "DUPLICATE_INVOICE_NUMBER" || af.rule_code === "DUPLICATE_FILE_HASH")
                );
              return (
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
                  <td style={{ color: disc > 0 ? "#fb7185" : "var(--text-secondary)", fontWeight: disc > 0 ? 600 : 400 }}>
                    {disc > 0 ? `₹${disc.toLocaleString("en-IN")}` : "₹0"}
                  </td>
                  <td>
                    <span style={{ fontWeight: 600 }}>
                      {(Number(doc.confidence_score || 0) * 100).toFixed(0)}%
                    </span>{" "}
                    <span style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                      ({doc.extraction_mode})
                    </span>
                  </td>
                  <td>
                    <span className={`badge badge-${doc.status}`}>{doc.status}</span>
                    {isDuplicate && (
                      <span className="badge badge-critical" style={{ marginLeft: 6 }}>
                        duplicate
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
            {filteredDocuments.length === 0 && (
              <tr>
                <td colSpan={11} style={{ textAlign: "center", color: "var(--text-secondary)", padding: 30 }}>
                  {documents.length === 0
                    ? "No documents ingested yet. Click Upload Documents above or seed a sample batch from Overview."
                    : "No documents match the selected filters."}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {selected && (
        <div className="card" style={{ marginTop: 20 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10, marginBottom: 12 }}>
            <div>
              <strong>Raw Extraction & Audit Data — {selected.filename}</strong>
              <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 3 }}>
                Confidence: {(Number(selected.confidence_score || 0) * 100).toFixed(1)}% • Mode:{" "}
                {selected.extraction_mode} • Vendor GSTIN: {selected.vendor?.gstin || "Missing"} • Findings:{" "}
                {selected.audit_findings.length}
              </div>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <button
                className={`btn ${detailView === "json" ? "btn-primary" : ""}`}
                onClick={() => setDetailView("json")}
              >
                Extracted JSON
              </button>
              <button
                className={`btn ${detailView === "raw" ? "btn-primary" : ""}`}
                onClick={() => setDetailView("raw")}
              >
                Raw PDF Text
              </button>
              <button className="btn" onClick={() => setSelected(null)}>
                Close
              </button>
            </div>
          </div>

          {selected.audit_findings.length > 0 && (
            <div style={{ marginBottom: 12, display: "flex", flexDirection: "column", gap: 6 }}>
              {selected.audit_findings.map((f) => (
                <div
                  key={f.id}
                  style={{
                    padding: "8px 12px",
                    borderRadius: 8,
                    background: "rgba(245, 158, 11, 0.08)",
                    border: "1px solid rgba(245, 158, 11, 0.25)",
                    fontSize: 12,
                  }}
                >
                  <span className={`badge badge-${f.severity}`} style={{ marginRight: 8 }}>
                    {f.severity}
                  </span>
                  <strong>{f.rule_code}:</strong> {f.message}
                </div>
              ))}
            </div>
          )}

          <div className="code-block" style={{ maxHeight: 380, overflowY: "auto" }}>
            {detailView === "json"
              ? JSON.stringify(selected.extracted_json, null, 2)
              : selected.raw_text || "No raw extracted text stored."}
          </div>
        </div>
      )}
    </div>
  );
}
