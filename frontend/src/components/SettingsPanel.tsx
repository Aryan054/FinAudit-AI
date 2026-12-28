import { Building2, ShieldCheck, Sliders } from "lucide-react";
import type { ObservabilitySummary, WorkspaceSettings } from "../types";
import { ObservabilityPanel } from "./ObservabilityPanel";

interface Props {
  settings: WorkspaceSettings | null;
  observability: ObservabilitySummary | null;
}

export function SettingsPanel({ settings, observability }: Props) {
  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Settings — Company, Users & Audit Configuration</h1>
          <p className="page-subtitle">
            Workspace tenant details, active compliance rule thresholds, rate limits, and Langfuse AI observability.
          </p>
        </div>
      </div>

      <div className="grid-2" style={{ marginBottom: 24 }}>
        <div className="card">
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 14 }}>
            <Building2 size={18} color="#a5b4fc" />
            <strong>Company & User Profile</strong>
          </div>
          <div style={{ display: "grid", gap: 10, fontSize: 14 }}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
              <span style={{ color: "var(--text-secondary)" }}>Company Name</span>
              <strong>{settings?.company_name || "—"}</strong>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
              <span style={{ color: "var(--text-secondary)" }}>Company ID</span>
              <span style={{ fontFamily: "monospace", fontSize: 12 }}>{settings?.company_id || "—"}</span>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
              <span style={{ color: "var(--text-secondary)" }}>Active User</span>
              <span>
                {settings?.user_name || "—"} ({settings?.user_email || "—"})
              </span>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
              <span style={{ color: "var(--text-secondary)" }}>Role / Team Size</span>
              <span>
                <span className="badge badge-approved">{settings?.user_role || "auditor"}</span>{" "}
                <span style={{ fontSize: 12, color: "var(--text-secondary)", marginLeft: 6 }}>
                  {settings?.users_count ?? 1} user(s)
                </span>
              </span>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
              <span style={{ color: "var(--text-secondary)" }}>Environment</span>
              <span style={{ fontFamily: "monospace" }}>{settings?.environment || "local"}</span>
            </div>
          </div>
        </div>

        <div className="card">
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 14 }}>
            <Sliders size={18} color="#34d399" />
            <strong>Compliance & AI Engine Configuration</strong>
          </div>
          <div style={{ display: "grid", gap: 10, fontSize: 14 }}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
              <span style={{ color: "var(--text-secondary)" }}>Gemini Model</span>
              <span style={{ fontFamily: "monospace" }}>
                {settings?.gemini_model || "gemini-2.5-flash"}{" "}
                <span
                  className={`badge ${settings?.gemini_configured ? "badge-approved" : "badge-needs_review"}`}
                  style={{ marginLeft: 6 }}
                >
                  {settings?.gemini_configured ? "API Ready" : "Fallback Active"}
                </span>
              </span>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
              <span style={{ color: "var(--text-secondary)" }}>HITL Confidence Threshold</span>
              <strong>{((settings?.confidence_threshold ?? 0.85) * 100).toFixed(0)}%</strong>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
              <span style={{ color: "var(--text-secondary)" }}>Math / GST Tolerance</span>
              <strong>₹{Number(settings?.math_tolerance ?? 1).toFixed(2)}</strong>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
              <span style={{ color: "var(--text-secondary)" }}>Vendor Price Spike Multiplier</span>
              <strong>{settings?.price_spike_multiplier ?? 1.35}x historical avg</strong>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
              <span style={{ color: "var(--text-secondary)" }}>Upload Rate Limit</span>
              <span>
                {settings?.rate_limit_requests ?? 30} req / {settings?.rate_limit_window_seconds ?? 60}s
              </span>
            </div>
          </div>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 24 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
          <ShieldCheck size={18} color="#fbbf24" />
          <strong>Active Automated Audit Controls</strong>
        </div>
        <p style={{ margin: 0, fontSize: 13, color: "var(--text-secondary)", lineHeight: 1.6 }}>
          Enforces GST subtotal/tax arithmetic, CGST/SGST/IGST slab reconciliation, line-item math,
          bank statement opening + credits - debits reconciliation, 15-character vendor GSTIN checks,
          SHA-256 & invoice number duplicate detection, historical vendor price spike alerts, and LangGraph HITL checkpoints.
        </p>
      </div>

      <ObservabilityPanel summary={observability} />
    </div>
  );
}
