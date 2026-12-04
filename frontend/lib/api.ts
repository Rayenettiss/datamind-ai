import type {
  JobResponse,
  ReportResponse,
  RunLogsResponse,
  RunsPage,
  RunStatusFilter,
  Stats,
  StreamEvent,
} from "@/lib/types";

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, { cache: "no-store", ...init });
  } catch {
    throw new ApiError(0, "Couldn't reach the backend. Check that it is running.");
  }
  if (!res.ok) {
    let message = `Request failed with status ${res.status}`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") message = body.detail;
    } catch {
      // corps non JSON : on garde le message par défaut
    }
    throw new ApiError(res.status, message);
  }
  return (await res.json()) as T;
}

export function startAnalysis(objective: string, file: File) {
  const formData = new FormData();
  formData.append("objective", objective);
  formData.append("file", file);
  return fetchJson<{ job_id: string }>("/analyse/", {
    method: "POST",
    body: formData,
  });
}

export const getStats = () => fetchJson<Stats>("/stats");

export function listRuns(params: {
  limit?: number;
  offset?: number;
  status?: RunStatusFilter;
} = {}) {
  const q = new URLSearchParams();
  if (params.limit !== undefined) q.set("limit", String(params.limit));
  if (params.offset !== undefined) q.set("offset", String(params.offset));
  if (params.status) q.set("status", params.status);
  const qs = q.toString();
  return fetchJson<RunsPage>(`/runs${qs ? `?${qs}` : ""}`);
}

export const getRunLogs = (id: string) =>
  fetchJson<RunLogsResponse>(`/runs/${encodeURIComponent(id)}/logs`);

export const getReport = (id: string) =>
  fetchJson<ReportResponse>(`/reports/${encodeURIComponent(id)}`);

export const getResult = (id: string) =>
  fetchJson<JobResponse>(`/result/${encodeURIComponent(id)}`);

export const getEvents = (id: string) =>
  fetchJson<{ events: StreamEvent[] }>(`/events/${encodeURIComponent(id)}`);

export const reportPdfUrl = (id: string, download = false) =>
  `${API_BASE_URL}/reports/${encodeURIComponent(id)}/pdf?download=${download ? 1 : 0}`;

export const reportHtmlUrl = (id: string) =>
  `${API_BASE_URL}/reports/${encodeURIComponent(id)}/html`;

export const streamUrl = (id: string) =>
  `${API_BASE_URL.replace(/^http/, "ws")}/stream/${encodeURIComponent(id)}`;
