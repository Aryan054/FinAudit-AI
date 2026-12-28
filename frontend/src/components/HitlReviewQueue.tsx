import { useEffect, useState } from "react";
import { CheckCircle2, Eye, XCircle } from "lucide-react";
import { api } from "../api/client";
import type { DocumentOut } from "../types";

interface Props {
  documents: DocumentOut[];
  reviewerEmail: string;
  initialInspectId?: string | null;
  onReviewed: () => void;
}

export function HitlReviewQueue({ documents, reviewerEmail, initialInspectId, onReviewed }: Props) {
  const flagged = documents.filter((d) => d.status === "needs_review");
  const [notesById, setNotesById] = useState<Record<string, string>>({});
  const [totalById, setTotalById] = useState<Record<string, string>>({});
  const [taxById, setTaxById] = useState<Record<string, string>>({});
  const [invById, setInvById] = useState<Record<string, string>>({});
  const [inspectDocId, setInspectDocId] = useState<string | null>(initialInspectId ?? null);
  const [blobUrls, setBlobUrls] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (initialInspectId) {
      setInspectDocId(initialInspectId);
    }
  }, [initialInspectId]);

  const activeInspectId = inspectDocId || (flagged.length === 1 ? flagged[0].id : null);

  useEffect(() => {
    if (!activeInspectId || blobUrls[activeInspectId]) return;
    const doc = flagged.find((d) => d.id === activeInspectId);
    if (!doc) return;
    const isPdf = doc.filename.toLowerCase().endsWith(".pdf") || doc.content_type === "application/pdf";
    const isImage = (doc.content_type || "").startsWith("image/");
    if (!isPdf && !isImage) return;

    let cancelled = false;
    api
      .fetchDocumentBlobUrl(activeInspectId)
      .then((url) => {
        if (!cancelled) {
          setBlobUrls((prev) => ({ ...prev, [activeInspectId]: url }));
        } else {
          URL.revokeObjectURL(url);
        }
      })
      .catch(() => {});

    return () => {
      cancelled = true;
    };
  }, [activeInspectId, blobUrls, flagged]);

  const handleDecision = async (doc: DocumentOut, decision: "approve" | "reject") => {
    setBusyId(doc.id);
    setError(null);
    try {
      const overrideTotal = totalById[doc.id];
      const overrideTax = taxById[doc.id];
      const overrideInv = invById[doc.id];
      await api.submitReview(doc.id, {
        decision,
        reviewer: reviewerEmail,
        review_notes:
          notesById[doc.id] || (decision === "approve" ? "Verified & approved." : "Rejected."),
        corrected_invoice_number: overrideInv?.trim() || undefined,
        corrected_total_tax: overrideTax ? Number(overrideTax) : undefined,
        corrected_total_amount: overrideTotal ? Number(overrideTotal) : undefined,
      });
      onReviewed();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Review failed");
    } finally {
      setBusyId(null);
    }
  };

  const renderOriginalPreview = (doc: DocumentOut) => {
    const blobUrl = blobUrls[doc.id];
    const isPdf =
      doc.filename.toLowerCase().endsWith(".pdf") || doc.content_type === "application/pdf";
    const isImage = (doc.content_type || "").startsWith("image/");

    if (isPdf) {
      return (
        <div>
          {blobUrl ? (
            <iframe
              src={blobUrl}
              title={`Original ${doc.filename}`}
              style={{
                width: "100%",
                height: 360,
                borderRadius: 10,
                border: "1px solid var(--border-subtle)",
                background: "#fff",
              }}
            />
          ) : (
            <div className="code-block" style={{ maxHeight: 360 }}>
              {doc.raw_text || "Loading authenticated PDF preview..."}
            </div>
          )}
          {doc.raw_text && (
            <details style={{ marginTop: 10 }}>
              <summary style={{ cursor: "pointer", fontSize: 12, color: "var(--text-secondary)" }}>
                View extracted PDF text (pypdf)
              </summary>
              <div className="code-block" style={{ marginTop: 6, maxHeight: 180 }}>
                {doc.raw_text}
              </div>
            </details>
          )}
        </div>
      );
    }

    if (isImage) {
      return blobUrl ? (
        <img
          src={blobUrl}
          alt={doc.filename}
          style={{
            maxWidth: "100%",
            maxHeight: 360,
            borderRadius: 10,
            border: "1px solid var(--border-subtle)",
          }}
        />
      ) : (
        <div className="code-block">Loading authenticated image preview...</div>
      );
    }

    return (
      <div className="code-block" style={{ maxHeight: 320, overflowY: "auto" }}>
        {doc.raw_text || "No preview text available."}
      </div>
    );
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Human-in-the-Loop (HITL) Review Queue</h1>
          <p className="page-subtitle">
            Inspect original documents alongside Gemini extractions, override figures if needed, and resume paused LangGraph checkpoints.
          </p>
        </div>
      </div>

      {error && (
        <div className="card" style={{ marginBottom: 16, borderColor: "rgba(244,63,94,0.4)", color: "#fb7185" }}>
          {error}
        </div>
      )}

      {flagged.length === 0 ? (
        <div className="card" style={{ textAlign: "center", padding: 40, color: "var(--text-secondary)" }}>
          All documents are verified — no paused HITL interrupts awaiting approval.
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
          {flagged.map((doc) => {
            const isInspecting = activeInspectId === doc.id;
            return (
              <div className="card" key={doc.id}>
                <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
                  <div>
                    <div style={{ fontSize: 16, fontWeight: 700 }}>
                      {doc.vendor?.name || "Unknown Vendor"} — {doc.invoice_number || doc.filename}
                    </div>
                    <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
                      File: {doc.filename} • Confidence: {(doc.confidence_score * 100).toFixed(0)}% • Mode:{" "}
                      {doc.extraction_mode} • Thread: <code>{doc.langgraph_thread_id}</code>
                    </div>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
                    <div style={{ textAlign: "right" }}>
                      <div style={{ fontSize: 20, fontWeight: 700 }}>
                        {doc.currency} {Number(doc.total_amount).toLocaleString("en-IN")}
                      </div>
                      <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                        Subtotal: {doc.subtotal} + Tax: {doc.total_tax} (Discrepancy: {doc.tax_discrepancy})
                      </div>
                    </div>
                    <button
                      className="btn"
                      onClick={() => setInspectDocId(isInspecting ? null : doc.id)}
                    >
                      <Eye size={14} /> {isInspecting ? "Hide Side-by-Side" : "Inspect Original"}
                    </button>
                  </div>
                </div>

                <div style={{ marginTop: 14, display: "flex", flexDirection: "column", gap: 8 }}>
                  {doc.audit_findings.map((f) => (
                    <div
                      key={f.id}
                      style={{
                        padding: "10px 12px",
                        borderRadius: 10,
                        background: "rgba(245, 158, 11, 0.08)",
                        border: "1px solid rgba(245, 158, 11, 0.25)",
                        fontSize: 13,
                      }}
                    >
                      <span className={`badge badge-${f.severity}`} style={{ marginRight: 8 }}>
                        {f.severity}
                      </span>
                      <strong>{f.rule_code}:</strong> {f.message}
                    </div>
                  ))}
                </div>

                {isInspecting && (
                  <div className="grid-2" style={{ marginTop: 16 }}>
                    <div>
                      <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 8, color: "var(--text-secondary)" }}>
                        ORIGINAL UPLOADED DOCUMENT ({doc.filename})
                      </div>
                      {renderOriginalPreview(doc)}
                    </div>
                    <div>
                      <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 8, color: "var(--text-secondary)" }}>
                        AI EXTRACTED STRUCTURED DATA (PRESERVED AUDIT TRAIL)
                      </div>
                      <div className="code-block" style={{ maxHeight: 360, overflowY: "auto" }}>
                        {JSON.stringify(doc.extracted_json, null, 2)}
                      </div>
                    </div>
                  </div>
                )}

                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "1fr 160px 150px 170px auto auto",
                    gap: 10,
                    marginTop: 16,
                    alignItems: "center",
                  }}
                >
                  <input
                    className="input"
                    placeholder="Auditor review notes..."
                    value={notesById[doc.id] || ""}
                    onChange={(e) => setNotesById((p) => ({ ...p, [doc.id]: e.target.value }))}
                  />
                  <input
                    className="input"
                    placeholder={`Inv # (${doc.invoice_number || "N/A"})`}
                    value={invById[doc.id] || ""}
                    onChange={(e) => setInvById((p) => ({ ...p, [doc.id]: e.target.value }))}
                  />
                  <input
                    className="input"
                    type="number"
                    placeholder={`Tax (${doc.total_tax})`}
                    value={taxById[doc.id] || ""}
                    onChange={(e) => setTaxById((p) => ({ ...p, [doc.id]: e.target.value }))}
                  />
                  <input
                    className="input"
                    type="number"
                    placeholder={`Total (${doc.total_amount})`}
                    value={totalById[doc.id] || ""}
                    onChange={(e) => setTotalById((p) => ({ ...p, [doc.id]: e.target.value }))}
                  />
                  <button
                    className="btn btn-success"
                    disabled={busyId === doc.id}
                    onClick={() => handleDecision(doc, "approve")}
                  >
                    <CheckCircle2 size={15} /> Approve & Resume
                  </button>
                  <button
                    className="btn btn-danger"
                    disabled={busyId === doc.id}
                    onClick={() => handleDecision(doc, "reject")}
                  >
                    <XCircle size={15} /> Reject
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
