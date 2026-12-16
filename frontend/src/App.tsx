import { useCallback, useEffect, useState } from "react";
import { api, clearAuthSession, getStoredAuth, setAuthLostHandler } from "./api/client";
import { AuthScreen } from "./components/AuthScreen";
import { DashboardOverview } from "./components/DashboardOverview";
import { DocumentExplorer } from "./components/DocumentExplorer";
import { FinancialQaChat } from "./components/FinancialQaChat";
import { HitlReviewQueue } from "./components/HitlReviewQueue";
import { ObservabilityPanel } from "./components/ObservabilityPanel";
import { Sidebar } from "./components/Sidebar";
import { UploadBatchPanel } from "./components/UploadBatchPanel";
import { VendorDirectory } from "./components/VendorDirectory";
import type {
  ActiveTab,
  AuthUser,
  DashboardOverview as OverviewType,
  DocumentOut,
  ObservabilitySummary,
  VendorAnalyticsItem,
} from "./types";

export function App() {
  const [currentUser, setCurrentUser] = useState<AuthUser | null>(() => getStoredAuth().user);
  const [activeTab, setActiveTab] = useState<ActiveTab>("overview");
  const [overview, setOverview] = useState<OverviewType | null>(null);
  const [documents, setDocuments] = useState<DocumentOut[]>([]);
  const [vendors, setVendors] = useState<VendorAnalyticsItem[]>([]);
  const [observability, setObservability] = useState<ObservabilitySummary | null>(null);
  const [seeding, setSeeding] = useState(false);

  const handleLogout = useCallback(async () => {
    await api.logout();
    setCurrentUser(null);
    setOverview(null);
    setDocuments([]);
    setVendors([]);
    setObservability(null);
    setActiveTab("overview");
    window.history.replaceState(null, "", "/login");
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
      const [ov, docs, vends, obs] = await Promise.all([
        api.getOverview(),
        api.listDocuments(),
        api.getVendors(),
        api.getObservability(),
      ]);
      setOverview(ov);
      setDocuments(docs);
      setVendors(vends);
      setObservability(obs);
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
        onSelect={setActiveTab}
        pendingReviewCount={overview?.pending_review ?? 0}
        currentUser={currentUser}
        onLogout={handleLogout}
      />
      <main className="main-content">
        {activeTab === "overview" && (
          <DashboardOverview overview={overview} seeding={seeding} onSeedDemo={handleSeedDemo} />
        )}
        {activeTab === "upload" && <UploadBatchPanel onUploaded={refreshAll} />}
        {activeTab === "hitl" && (
          <HitlReviewQueue
            documents={documents}
            reviewerEmail={currentUser.email}
            onReviewed={refreshAll}
          />
        )}
        {activeTab === "documents" && <DocumentExplorer documents={documents} />}
        {activeTab === "vendors" && <VendorDirectory vendors={vendors} />}
        {activeTab === "qa" && <FinancialQaChat />}
        {activeTab === "observability" && <ObservabilityPanel summary={observability} />}
      </main>
    </div>
  );
}

export default App;
