import {
  AlertTriangle,
  Building2,
  FileBarChart2,
  FileSearch,
  LayoutDashboard,
  LogOut,
  MessageSquareText,
  Settings,
  ShieldAlert,
} from "lucide-react";
import type { ActiveTab, AuthUser } from "../types";

interface SidebarProps {
  activeTab: ActiveTab;
  onSelect: (tab: ActiveTab) => void;
  pendingReviewCount: number;
  unresolvedFindingsCount: number;
  currentUser: AuthUser;
  onLogout: () => void;
}

export function Sidebar({
  activeTab,
  onSelect,
  pendingReviewCount,
  unresolvedFindingsCount,
  currentUser,
  onLogout,
}: SidebarProps) {
  const navItems: { id: ActiveTab; label: string; icon: JSX.Element; badge?: number; badgeClass?: string }[] = [
    { id: "overview", label: "Overview", icon: <LayoutDashboard size={17} /> },
    { id: "documents", label: "Documents", icon: <FileSearch size={17} /> },
    {
      id: "findings",
      label: "Audit Findings",
      icon: <ShieldAlert size={17} />,
      badge: unresolvedFindingsCount,
      badgeClass: "badge-critical",
    },
    {
      id: "review",
      label: "Review Queue",
      icon: <AlertTriangle size={17} />,
      badge: pendingReviewCount,
      badgeClass: "badge-needs_review",
    },
    { id: "vendors", label: "Vendors", icon: <Building2 size={17} /> },
    { id: "ai", label: "Financial AI", icon: <MessageSquareText size={17} /> },
    { id: "reports", label: "Reports", icon: <FileBarChart2 size={17} /> },
    { id: "settings", label: "Settings", icon: <Settings size={17} /> },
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
              <span className={`badge ${item.badgeClass || "badge-needs_review"}`}>
                {item.badge}
              </span>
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
