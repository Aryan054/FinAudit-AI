import { useEffect, useState } from "react";
import { RefreshCw, UploadCloud } from "lucide-react";
import { api } from "../api/client";
import type { BatchStatusResponse, BatchUploadResponse } from "../types";

export function UploadBatchPanel({ onUploaded }: { onUploaded: () => void }) {
  const [files, setFiles] = useState<File[]>([]);
  const [idempotencyKey, setIdempotencyKey] = useState(() => `batch-${Date.now()}`);
  const [uploading, setUploading] = useState(false);
  const [result, setResult] = useState<BatchUploadResponse | null>(null);
  const [batchStatus, setBatchStatus] = useState<BatchStatusResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!result?.batch_id) return;
    const currentStatus = batchStatus?.status || result.status;
    if (currentStatus !== "queued" && currentStatus !== "processing") return;

    const timer = window.setInterval(async () => {
      try {
        const status = await api.getBatchStatus(result.batch_id);
        setBatchStatus(status);
        onUploaded();
      } catch {
        // Ignore transient polling errors
      }
    }, 2500);
    return () => window.clearInterval(timer);
  }, [result, batchStatus?.status, onUploaded]);

  const handleSubmit = async () => {
    if (files.length === 0) return;
    setUploading(true);
    setError(null);
    try {
      const res = await api.uploadBatch(files, idempotencyKey);
      setResult(res);
      const status = await api.getBatchStatus(res.batch_id);
      setBatchStatus(status);
      onUploaded();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  };

  const refreshStatus = async () => {
    if (!result?.batch_id) return;
    const status = await api.getBatchStatus(result.batch_id);
    setBatchStatus(status);
    onUploaded();
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Multi-File Batch Ingestion</h1>
          <p className="page-subtitle">
            Async Celery + Redis queue with Idempotency-Key deduplication and sliding-window rate limiting.
          </p>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 20 }}>
        <label className="dropzone" style={{ display: "block" }}>
          <input
            type="file"
            multiple
            accept=".pdf,.txt,.csv,.json,.png,.jpg,.jpeg"
            style={{ display: "none" }}
            onChange={(e) => setFiles(Array.from(e.target.files || []))}
          />
          <UploadCloud size={34} color="#6366f1" style={{ marginBottom: 10 }} />
          <div style={{ fontWeight: 600, fontSize: 15 }}>
            Click to select messy B2B invoices, bank statements, or tax PDFs
          </div>
          <div style={{ color: "var(--text-secondary)", fontSize: 13, marginTop: 4 }}>
            Supports PDF, PNG/JPG, TXT, CSV, JSON — processed asynchronously by LangGraph agents
          </div>
          {files.length > 0 && (
            <div style={{ marginTop: 14, color: "#a5f3fc", fontSize: 13 }}>
              Selected {files.length} file(s): {files.map((f) => f.name).join(", ")}
            </div>
          )}
        </label>

        <div style={{ display: "flex", gap: 12, marginTop: 16, alignItems: "center", flexWrap: "wrap" }}>
          <div style={{ flex: 1, minWidth: 240 }}>
            <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 4 }}>
              Idempotency-Key Header (prevents duplicate financial ledger corruption)
            </div>
            <input
              className="input"
              value={idempotencyKey}
              onChange={(e) => setIdempotencyKey(e.target.value)}
            />
          </div>
          <button
            className="btn btn-primary"
            style={{ marginTop: 18 }}
            disabled={files.length === 0 || uploading}
            onClick={handleSubmit}
          >
            {uploading ? "Dispatching to Celery..." : "Upload & Run Multi-Agent Audit"}
          </button>
          <button
            className="btn"
            style={{ marginTop: 18 }}
            onClick={() => setIdempotencyKey(`batch-${Date.now()}`)}
          >
            New Key
          </button>
        </div>

        {error && (
          <div style={{ marginTop: 12, color: "#fb7185", fontSize: 13 }}>Error: {error}</div>
        )}
      </div>

      {result && (
        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
            <div>
              <span style={{ fontWeight: 700 }}>Batch {result.batch_id}</span>
              {result.idempotent_replay && (
                <span className="badge badge-queued" style={{ marginLeft: 10 }}>
                  Idempotent Replay (Cached)
                </span>
              )}
            </div>
            <button className="btn" onClick={refreshStatus}>
              <RefreshCw size={14} /> Refresh Celery Status
            </button>
          </div>
          <div style={{ fontSize: 13, color: "var(--text-secondary)", marginBottom: 12 }}>
            Status: <strong>{batchStatus?.status || result.status}</strong> • Total:{" "}
            {batchStatus?.total_files ?? result.total_files} • Completed:{" "}
            {batchStatus?.completed_files ?? 0} • Flagged HITL: {batchStatus?.flagged_files ?? 0}
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Filename</th>
                  <th>Document ID</th>
                  <th>Celery Task</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {(batchStatus?.documents || result.documents).map((d) => (
                  <tr key={d.document_id}>
                    <td>{d.filename}</td>
                    <td style={{ fontFamily: "monospace", fontSize: 12 }}>{d.document_id}</td>
                    <td style={{ fontFamily: "monospace", fontSize: 12 }}>{d.celery_task_id || "eager"}</td>
                    <td>
                      <span className={`badge badge-${d.status}`}>{d.status}</span>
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

