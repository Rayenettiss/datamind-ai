// Types miroirs des contrats backend (C6–C9)
export type JobStatus = "PENDING" | "RUNNING" | "DONE" | "FAILED";
export type RunStatusFilter = "DONE" | "FAILED" | "RUNNING";

export interface RunSummary {
  job_id: string;
  source_file: string;
  objective: string;
  status: JobStatus;
  started_at: string;
  ended_at: string | null;
  duration_seconds: number | null;
  total_tokens: number | null;
  cost_usd: number | null;
  error_code: string | null;
  has_report: boolean;
}

export interface RunsPage {
  items: RunSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface Stats {
  total_runs: number;
  done_runs: number;
  failed_runs: number;
  running_runs: number;
  success_rate: number | null;
  avg_duration_seconds: number | null;
  avg_cost_usd: number | null;
  avg_total_tokens: number | null;
  cost_tracked_runs: number;
}

export interface SandboxResult {
  stdout: string;
  stderr: string;
  returncode: number;
  error_code: string | null;
  artifacts: string[];
  duration_ms: number;
}

export interface Usage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cost_usd: number | null;
  source: "api" | "estimated" | "mixed" | null;
}

export type ImpactKind = "negative" | "positive" | "neutral";

export interface RiskFactor {
  factor: string;
  description: string;
  impact: ImpactKind;
}

export interface ReportMetric {
  name: string;
  value: string | number;
  unit: string | null;
  context: string | null;
}

export interface ReportTable {
  title: string;
  columns: string[];
  rows: (string | number)[][];
}

export interface ReportChart {
  file: string;
  caption: string;
}

export interface ReporterReport {
  title: string;
  executive_summary: string;
  status: "success" | "partial" | "failure";
  metrics: ReportMetric[];
  tables: ReportTable[];
  charts: ReportChart[];
  risk_factors: RiskFactor[];
  conclusions: string[];
  limitations: string[];
}

export interface PipelineResult {
  status: "DONE" | "FAILED";
  error: string | null;
  error_code: string | null;
  plan?: string;
  code?: string;
  attempts?: number;
  sandbox_result?: SandboxResult;
  summary?: string;
  report?: ReporterReport | null;
  charts?: string[];
  report_pdf?: string | null;
  report_html?: string | null;
  report_warnings?: string[];
  usage?: Usage;
}

export interface JobResponse {
  job_id: string;
  status: JobStatus;
  result: PipelineResult | null;
  error: string | null;
}

export interface RunRecord {
  job_id: string;
  source_file: string;
  objective: string;
  status: JobStatus;
  started_at: string;
  ended_at: string | null;
  total_tokens: number | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  cost_usd: number | null;
  tokens_source: "api" | "estimated" | "mixed" | null;
  error_code: string | null;
  final_result: PipelineResult | null;
}

export interface AgentLog {
  id: number;
  job_id: string;
  agent_name: string;
  message_type: string;
  content: string;
  tokens_used: number | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  cost_usd: number | null;
  duration_ms: number | null;
  created_at: string;
}

export interface RunLogsResponse {
  run: RunRecord;
  logs: AgentLog[];
}

export interface ReportResponse {
  job_id: string;
  status: JobStatus;
  pdf_url: string | null;
  html_url: string | null;
  report: ReporterReport | null;
  charts: { name: string; url: string }[];
  warnings: string[];
}

export type AgentKey = "PLANNER" | "EXECUTOR" | "CRITIC" | "REPORTER";

export interface StreamEvent {
  seq?: number;
  ts?: number;
  agent?: AgentKey | "SYSTEM";
  status?: string;
  content?: string;
  attempts?: number;
  report_available?: boolean;
  event?: "PIPELINE_DONE" | "PIPELINE_FAILED";
  result?: PipelineResult;
  error_code?: string;
  error?: string;
  [key: string]: unknown;
}
