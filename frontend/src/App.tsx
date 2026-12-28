import { useCallback, useEffect, useState } from "react";
import { api, clearAuthSession, getStoredAuth, setAuthLostHandler } from "./api/client";
import { AuditFindingsPanel } from "./components/AuditFindingsPanel";
import { AuthScreen } from "./components/AuthScreen";
import { DashboardOverview } from "./components/DashboardOverview";
import { DocumentExplorer } from "./components/DocumentExplorer";
import { FinancialQaChat } from "./components/FinancialQaChat";
import { HitlReviewQueue } from "./components/HitlReviewQueue";
import { ReportsPanel } from "./components/ReportsPanel";
import { SettingsPanel } from "./components/SettingsPanel";
import { Sidebar } from "./components/Sidebar";
import { VendorDirectory } from "./components/VendorDirectory";
import type {
  ActiveTab,
  AuditFindingItem,
  AuthUser,
  DashboardOverview as OverviewType,
  DocumentOut,
  ObservabilitySummary,
  VendorAnalyticsItem,
  WorkspaceSettings,
} from "./types";

export function App() {
  const [currentUser, setCurrentUser] = useState<AuthUser | null>(() => getStoredAuth().user);
  const [activeTab, setActiveTab] = useState<ActiveTab>("overview");
  const [reviewDocumentId, setReviewDocumentId] = useState<string | null>(null);
  const [overview, setOverview] = useState<OverviewType | null>(null);
  const [documents, setDocuments] = useState<DocumentOut[]>([]);
  const [findings, setFindings] = useState<AuditFindingItem[]>([]);
  const [vendors, setVendors] = useState<VendorAnalyticsItem[]>([]);
  const [observability, setObservability] = useState<ObservabilitySummary | null>(null);
  const [settings, setSettings] = useState<WorkspaceSettings | null>(null);
  const [seeding, setSeeding] = useState(false);

  const handleLogout = useCallback(async () => {
    await api.logout();
    setCurrentUser(null);
    setOverview(null);
    setDocuments([]);
    setFindings([]);
    setVendors([]);
    setObservability(null);
    setSettings(null);
    setReviewDocumentId(null);
    setActiveTab("overview");
    window.history.replaceState(null, "", "/login");
  }, []);

  const handleNavigate = useCallback((tab: ActiveTab, documentId?: string) => {
    if (documentId) {
      setReviewDocumentId(documentId);
    }
    setActiveTab(tab);
  }, []);

  useEffect(() => {
    setAuthLostHandler(() => {
      clearAuthSession();
      setCurrentUser(null);
    });
    return () => setAuthLostHandler(null);
  }, []);

  const refreshAll = useCallback(async () => {
    if (!currentUser) return;
    try {
      const [ov, docs, finds, vends, obs, wsSettings] = await Promise.all([
        api.getOverview(),
        api.listDocuments(),
        api.getFindings(),
        api.getVendors(),
        api.getObservability(),
        api.getSettings(),
      ]);
      setOverview(ov);
      setDocuments(docs);
      setFindings(finds);
      setVendors(vends);
      setObservability(obs);
      setSettings(wsSettings);
    } catch {
      // Handled by authFetch / network errors
    }
  }, [currentUser]);

  useEffect(() => {
    refreshAll();
  }, [refreshAll, activeTab]);

  useEffect(() => {
    if (!currentUser) return;
    const hasPendingDocs = documents.some(
      (d) => d.status === "queued" || d.status === "processing"
    );
    if (!hasPendingDocs) return;
    const timer = window.setInterval(() => {
      refreshAll();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [currentUser, documents, refreshAll]);

  if (!currentUser) {
    return (
      <AuthScreen
        onAuthenticated={(user) => {
          setCurrentUser(user);
          setActiveTab("overview");
          if (window.location.pathname === "/login" || window.location.pathname === "/register") {
            window.history.replaceState(null, "", "/");
          }
        }}
      />
    );
  }

  const handleSeedDemo = async () => {
    setSeeding(true);
    try {
      await api.seedDemo();
      await refreshAll();
    } finally {
      setSeeding(false);
    }
  };

  return (
    <div className="app-shell">
      <Sidebar
        activeTab={activeTab}
        onSelect={(tab) => handleNavigate(tab)}
        pendingReviewCount={overview?.pending_review ?? 0}
        unresolvedFindingsCount={
          overview?.unresolved_findings_count ?? findings.filter((f) => !f.resolved).length
        }
        currentUser={currentUser}
        onLogout={handleLogout}
      />
      <main className="main-content">
        {activeTab === "overview" && (
          <DashboardOverview
            overview={overview}
            seeding={seeding}
            onSeedDemo={handleSeedDemo}
            onNavigate={handleNavigate}
          />
        )}
        {activeTab === "documents" && (
          <DocumentExplorer documents={documents} onUploaded={refreshAll} />
        )}
        {activeTab === "findings" && (
          <AuditFindingsPanel findings={findings} onNavigate={handleNavigate} />
        )}
        {activeTab === "review" && (
          <HitlReviewQueue
            documents={documents}
            reviewerEmail={currentUser.email}
            initialInspectId={reviewDocumentId}
            onReviewed={refreshAll}
          />
        )}
        {activeTab === "vendors" && <VendorDirectory vendors={vendors} />}
        {activeTab === "ai" && <FinancialQaChat />}
        {activeTab === "reports" && (
          <ReportsPanel
            overview={overview}
            documents={documents}
            findings={findings}
            vendors={vendors}
          />
        )}
        {activeTab === "settings" && (
          <SettingsPanel settings={settings} observability={observability} />
        )}
      </main>
    </div>
  );
}

export default App;
