export interface AuthUser {
  id: string;
  name: string;
  email: string;
  company_id?: string | null;
  company_name?: string | null;
  is_active: boolean;
  created_at?: string | null;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: AuthUser;
}

export interface VendorOut {
  id: string;
  name: string;
  gstin?: string | null;
  tax_id?: string | null;
  email?: string | null;
}

export interface LineItemOut {
  id: string;
  description: string;
  hsn_sac_code?: string | null;
  quantity: string | number;
  unit_price: string | number;
  tax_rate: string | number;
  tax_amount: string | number;
  line_total: string | number;
}

export interface FindingOut {
  id: string;
  rule_code: string;
  severity: string;
  message: string;
  details?: Record<string, unknown> | null;
  resolved: boolean;
}

export interface DocumentOut {
  id: string;
  batch_id?: string | null;
  filename: string;
  content_type?: string;
  document_type: string;
  invoice_number?: string | null;
  invoice_date?: string | null;
  due_date?: string | null;
  payment_status: string;
  currency: string;
  subtotal: string | number;
  cgst: string | number;
  sgst: string | number;
  igst: string | number;
  other_tax: string | number;
  total_tax: string | number;
  total_amount: string | number;
  tax_discrepancy: string | number;
  confidence_score: number;
  extraction_mode: string;
  status: string;
  requires_human_review: boolean;
  langgraph_thread_id?: string | null;
  notes?: string | null;
  raw_text?: string | null;
  compliance_summary?: Record<string, unknown> | null;
  extracted_json?: Record<string, unknown> | null;
  human_review_notes?: string | null;
  reviewed_by?: string | null;
  reviewed_at?: string | null;
  langfuse_trace_id?: string | null;
  token_usage: number;
  processing_latency_ms: number;
  created_at?: string | null;
  vendor?: VendorOut | null;
  line_items: LineItemOut[];
  audit_findings: FindingOut[];
}

export interface BatchUploadResponse {
  batch_id: string;
  idempotency_key?: string | null;
  idempotent_replay: boolean;
  status: string;
  total_files: number;
  documents: {
    document_id: string;
    filename: string;
    status: string;
    celery_task_id?: string | null;
  }[];
}

export interface BatchStatusResponse {
  batch_id: string;
  status: string;
  total_files: number;
  completed_files: number;
  flagged_files: number;
  failed_files: number;
  documents: {
    document_id: string;
    filename: string;
    status: string;
    celery_task_id?: string | null;
  }[];
}

export interface ChartSpec {
  type: "bar" | "line" | "pie" | "kpi" | "table";
  title: string;
  x_key?: string | null;
  y_key?: string | null;
  data: Record<string, unknown>[];
}

export interface SemanticMatch {
  document_id: string;
  invoice_number?: string | null;
  vendor_name?: string | null;
  chunk_text: string;
  similarity: number;
}

export interface QAResponse {
  question: string;
  answer: string;
  sql_query?: string | null;
  sql_rows: Record<string, unknown>[];
  semantic_matches: SemanticMatch[];
  chart?: ChartSpec | null;
  trace_id?: string | null;
  latency_ms: number;
  token_usage: number;
}

export interface DashboardOverview {
  total_documents: number;
  pending_review: number;
  approved_documents: number;
  rejected_documents: number;
  overdue_count: number;
  overdue_value: string | number;
  total_audited_value: string | number;
  total_tax_discrepancy: string | number;
  avg_confidence: number;
  vendor_breakdown: {
    vendor: string;
    documents: number;
    total_amount: number;
    tax_discrepancy: number;
  }[];
  monthly_spending: {
    month: string;
    total_amount: number;
    total_tax: number;
    count: number;
  }[];
  status_breakdown: { status: string; count: number }[];
}

export interface VendorAnalyticsItem {
  vendor_id: string;
  vendor_name: string;
  gstin?: string | null;
  invoice_count: number;
  duplicate_count?: number;
  total_spend: string | number;
  overdue_count: number;
  overdue_value: string | number;
  total_tax_discrepancy: string | number;
  audit_findings_count: number;
  recent_invoices: {
    document_id: string;
    invoice_number?: string | null;
    invoice_date?: string | null;
    due_date?: string | null;
    payment_status: string;
    total_amount: number;
    status: string;
    findings_count: number;
    is_duplicate?: boolean;
  }[];
}

export interface ObservabilitySummary {
  langfuse_enabled: boolean;
  langfuse_configured: boolean;
  langfuse_host: string;
  total_traces: number;
  total_tokens: number;
  avg_latency_ms: number;
  failed_steps: number;
  recent_metrics: {
    id: string;
    trace_id: string;
    workflow: string;
    agent_step: string;
    model_name: string;
    total_tokens: number;
    latency_ms: number;
    status: string;
    created_at?: string | null;
  }[];
}

export type ActiveTab =
  | "overview"
  | "upload"
  | "hitl"
  | "documents"
  | "vendors"
  | "qa"
  | "observability";

