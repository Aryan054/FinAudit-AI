import {
  Activity,
  AlertTriangle,
  Building2,
  FileSearch,
  LayoutDashboard,
  LogOut,
  MessageSquareText,
  UploadCloud,
} from "lucide-react";
import type { ActiveTab, AuthUser } from "../types";

interface SidebarProps {
  activeTab: ActiveTab;
  onSelect: (tab: ActiveTab) => void;
  pendingReviewCount: number;
  currentUser: AuthUser;
  onLogout: () => void;
}

export function Sidebar({
  activeTab,
  onSelect,
  pendingReviewCount,
  currentUser,
  onLogout,
}: SidebarProps) {
  const navItems: { id: ActiveTab; label: string; icon: JSX.Element; badge?: number }[] = [
    { id: "overview", label: "Audit Overview", icon: <LayoutDashboard size={17} /> },
    { id: "upload", label: "Batch Ingestion", icon: <UploadCloud size={17} /> },
    {
      id: "hitl",
      label: "HITL Review Queue",
      icon: <AlertTriangle size={17} />,
      badge: pendingReviewCount,
    },
    { id: "documents", label: "Ledger & Docs", icon: <FileSearch size={17} /> },
    { id: "vendors", label: "Vendor Analytics", icon: <Building2 size={17} /> },
    { id: "qa", label: "Financial Q&A SQL", icon: <MessageSquareText size={17} /> },
    { id: "observability", label: "Langfuse Tracing", icon: <Activity size={17} /> },
  ];

  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-badge">FA</div>
        <div>
          <div style={{ fontWeight: 700, fontSize: 16 }}>FinAudit AI</div>
          <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>Multi-Agent Audit Copilot</div>
        </div>
      </div>

      <nav className="nav-list">
        {navItems.map((item) => (
          <button
            key={item.id}
            className={`nav-btn ${activeTab === item.id ? "active" : ""}`}
            onClick={() => onSelect(item.id)}
          >
            <span style={{ display: "flex", alignItems: "center", gap: 10 }}>
              {item.icon}
              {item.label}
            </span>
            {item.badge !== undefined && item.badge > 0 && (
              <span className="badge badge-needs_review">{item.badge}</span>
            )}
          </button>
        ))}
      </nav>

      <div
        className="card"
        style={{
          marginTop: "auto",
          padding: 14,
          fontSize: 12,
          color: "var(--text-secondary)",
          display: "flex",
          flexDirection: "column",
          gap: 10,
        }}
      >
        <div>
          <div style={{ color: "var(--text-primary)", fontWeight: 600 }}>{currentUser.name}</div>
          <div style={{ fontSize: 11 }}>{currentUser.email}</div>
          {currentUser.company_name && (
            <div style={{ fontSize: 11, color: "#a5b4fc", marginTop: 2 }}>
              {currentUser.company_name}
            </div>
          )}
        </div>
        <button className="btn" onClick={onLogout} style={{ justifyContent: "center" }}>
          <LogOut size={14} /> Logout
        </button>
      </div>
    </aside>
  );
}
