import type {
  AuditFindingItem,
  AuthUser,
  BatchStatusResponse,
  BatchUploadResponse,
  DashboardOverview,
  DocumentOut,
  ObservabilitySummary,
  QAResponse,
  TokenResponse,
  VendorAnalyticsItem,
  WorkspaceSettings,
} from "../types";

function resolveApiBase(): string {
  const raw = (import.meta.env.VITE_API_BASE_URL || "").trim().replace(/\/+$/, "");
  if (!raw) return "/api/v1";

  const withScheme = /^https?:\/\//i.test(raw)
    ? raw
    : `${/^(localhost|127\.0\.0\.1)(:|\/|$)/i.test(raw) ? "http" : "https"}://${raw}`;

  return withScheme.endsWith("/api/v1") ? withScheme : `${withScheme}/api/v1`;
}

const BASE = resolveApiBase();

const ACCESS_KEY = "finaudit_access_token";
const REFRESH_KEY = "finaudit_refresh_token";
const USER_KEY = "finaudit_user";

let onAuthLost: (() => void) | null = null;
export function setAuthLostHandler(handler: (() => void) | null) {
  onAuthLost = handler;
}

export function getStoredAuth(): {
  accessToken: string | null;
  refreshToken: string | null;
  user: AuthUser | null;
} {
  const accessToken = localStorage.getItem(ACCESS_KEY);
  const refreshToken = localStorage.getItem(REFRESH_KEY);
  const rawUser = localStorage.getItem(USER_KEY);
  let user: AuthUser | null = null;
  if (rawUser) {
    try {
      user = JSON.parse(rawUser) as AuthUser;
    } catch {
      user = null;
    }
  }
  return { accessToken, refreshToken, user };
}

export function saveAuthSession(tokens: TokenResponse) {
  localStorage.setItem(ACCESS_KEY, tokens.access_token);
  localStorage.setItem(REFRESH_KEY, tokens.refresh_token);
  localStorage.setItem(USER_KEY, JSON.stringify(tokens.user));
}

export function clearAuthSession() {
  localStorage.removeItem(ACCESS_KEY);
  localStorage.removeItem(REFRESH_KEY);
  localStorage.removeItem(USER_KEY);
}

let refreshPromise: Promise<string | null> | null = null;

async function tryRefreshToken(): Promise<string | null> {
  if (refreshPromise) return refreshPromise;
  const { refreshToken } = getStoredAuth();
  if (!refreshToken) return null;

  refreshPromise = (async () => {
    try {
      const res = await fetch(`${BASE}/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (!res.ok) {
        clearAuthSession();
        onAuthLost?.();
        return null;
      }
      const data = (await res.json()) as TokenResponse;
      saveAuthSession(data);
      return data.access_token;
    } catch {
      return null;
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

async function authFetch(input: string, init: RequestInit = {}, retry = true): Promise<Response> {
  const { accessToken } = getStoredAuth();
  const headers = new Headers(init.headers || {});
  if (accessToken) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }

  const res = await fetch(input, { ...init, headers });
  if (res.status === 401 && retry) {
    const newToken = await tryRefreshToken();
    if (newToken) {
      headers.set("Authorization", `Bearer ${newToken}`);
      return fetch(input, { ...init, headers });
    }
    clearAuthSession();
    onAuthLost?.();
  }
  return res;
}

async function handleJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const errText = await res.text();
    let message = errText || `HTTP ${res.status}`;
    try {
      const parsed = JSON.parse(errText);
      if (parsed && typeof parsed.detail === "string") {
        message = parsed.detail;
      } else if (parsed && Array.isArray(parsed.detail) && parsed.detail[0]?.msg) {
        message = String(parsed.detail[0].msg);
      }
    } catch {
      // Non-JSON error body
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

export const api = {
  // Authentication
  authStatus: () => fetch(`${BASE}/auth/status`).then(handleJson<{ registered: boolean }>),

  register: (payload: { name: string; email: string; password: string; company_name?: string }) =>
    fetch(`${BASE}/auth/register`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
      .then(handleJson<TokenResponse>)
      .then((data) => {
        saveAuthSession(data);
        return data;
      }),

  login: (payload: { email: string; password: string }) =>
    fetch(`${BASE}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
      .then(handleJson<TokenResponse>)
      .then((data) => {
        saveAuthSession(data);
        return data;
      }),

  logout: async () => {
    const { refreshToken } = getStoredAuth();
    try {
      if (refreshToken) {
        await fetch(`${BASE}/auth/logout`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: refreshToken }),
        });
      }
    } finally {
      clearAuthSession();
    }
  },

  me: () => authFetch(`${BASE}/auth/me`).then(handleJson<AuthUser>),

  // Analytics & Documents
  getOverview: () => authFetch(`${BASE}/analytics/overview`).then(handleJson<DashboardOverview>),
  getVendors: () => authFetch(`${BASE}/analytics/vendors`).then(handleJson<VendorAnalyticsItem[]>),
  getFindings: (params?: { severity?: string; resolved?: boolean }) => {
    const q = new URLSearchParams();
    if (params?.severity) q.set("severity", params.severity);
    if (params?.resolved !== undefined) q.set("resolved", String(params.resolved));
    const qs = q.toString();
    return authFetch(`${BASE}/analytics/findings${qs ? `?${qs}` : ""}`).then(
      handleJson<AuditFindingItem[]>
    );
  },
  getSettings: () => authFetch(`${BASE}/analytics/settings`).then(handleJson<WorkspaceSettings>),
  getObservability: () =>
    authFetch(`${BASE}/analytics/observability`).then(handleJson<ObservabilitySummary>),

  listDocuments: (params?: { status?: string; requires_review?: boolean; limit?: number }) => {
    const q = new URLSearchParams();
    q.set("limit", String(params?.limit ?? 200));
    if (params?.status) q.set("status", params.status);
    if (params?.requires_review !== undefined) q.set("requires_review", String(params.requires_review));
    return authFetch(`${BASE}/documents?${q.toString()}`).then(handleJson<DocumentOut[]>);
  },

  fetchDocumentBlobUrl: async (documentId: string): Promise<string> => {
    const res = await authFetch(`${BASE}/documents/${documentId}/file`);
    if (!res.ok) throw new Error(`Failed to load file (${res.status})`);
    const blob = await res.blob();
    return URL.createObjectURL(blob);
  },

  uploadBatch: (files: File[], idempotencyKey?: string) => {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    const headers: Record<string, string> = {};
    if (idempotencyKey?.trim()) {
      headers["Idempotency-Key"] = idempotencyKey.trim();
    }
    return authFetch(`${BASE}/documents/batch-upload`, {
      method: "POST",
      headers,
      body: fd,
    }).then(handleJson<BatchUploadResponse>);
  },

  getBatchStatus: (batchId: string) =>
    authFetch(`${BASE}/documents/batches/${batchId}`).then(handleJson<BatchStatusResponse>),

  submitReview: (
    documentId: string,
    payload: {
      decision: "approve" | "reject";
      reviewer: string;
      review_notes?: string;
      corrected_invoice_number?: string;
      corrected_subtotal?: number;
      corrected_total_tax?: number;
      corrected_total_amount?: number;
      corrected_payment_status?: "paid" | "unpaid" | "overdue" | "partial";
    }
  ) =>
    authFetch(`${BASE}/documents/${documentId}/review`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then(handleJson<{ document_id: string; status: string }>),

  askQuestion: (question: string) =>
    authFetch(`${BASE}/qa/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, top_k_notes: 5 }),
    }).then(handleJson<QAResponse>),

  seedDemo: () =>
    authFetch(`${BASE}/demo/seed`, { method: "POST" }).then(handleJson<BatchUploadResponse>),
};
