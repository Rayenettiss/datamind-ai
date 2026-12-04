import type { AgentKey, JobStatus, PipelineResult, StreamEvent } from "@/lib/types";

export interface AgentActivity {
  state: "idle" | "running" | "done" | "skipped";
  content?: string;
  attempts?: number;
  receivedAt?: number;
}

export interface JobState {
  status: JobStatus;
  agents: Record<AgentKey, AgentActivity>;
  lastSeq: number;
  notices: string[];
  contextNotes: string[];
  error: string | null;
  errorCode: string | null;
  result: PipelineResult | null;
  reportAvailable: boolean;
  finished: boolean;
}

export const initialJobState: JobState = {
  status: "PENDING",
  agents: {
    PLANNER: { state: "idle" },
    EXECUTOR: { state: "idle" },
    CRITIC: { state: "idle" },
    REPORTER: { state: "idle" },
  },
  lastSeq: -1,
  notices: [],
  contextNotes: [],
  error: null,
  errorCode: null,
  result: null,
  reportAvailable: false,
  finished: false,
};

const AGENTS: AgentKey[] = ["PLANNER", "EXECUTOR", "CRITIC", "REPORTER"];

export function applyEvent(state: JobState, evt: StreamEvent): JobState {
  if (typeof evt.seq === "number") {
    if (evt.seq <= state.lastSeq) return state;
  }
  const lastSeq = typeof evt.seq === "number" ? evt.seq : state.lastSeq;
  const now = Date.now();

  if (evt.event === "PIPELINE_DONE") {
    const failed = evt.status === "FAILED";
    const result = evt.result ?? null;
    return {
      ...state,
      lastSeq,
      status: failed ? "FAILED" : "DONE",
      result,
      error: failed ? (result?.error ?? evt.error ?? state.error) : null,
      errorCode: failed ? (result?.error_code ?? state.errorCode) : null,
      reportAvailable: Boolean(result?.report_pdf || result?.report_html) || state.reportAvailable,
      finished: true,
    };
  }

  if (evt.event === "PIPELINE_FAILED") {
    return {
      ...state,
      lastSeq,
      status: "FAILED",
      error: evt.error ?? state.error,
      errorCode: evt.error_code ?? state.errorCode,
      finished: true,
    };
  }

  if (evt.agent === "SYSTEM") {
    if (evt.status === "warning" && evt.content) {
      return { ...state, lastSeq, notices: [...state.notices, evt.content] };
    }
    return { ...state, lastSeq };
  }

  if (evt.agent && AGENTS.includes(evt.agent as AgentKey)) {
    const agent = evt.agent as AgentKey;
    if (evt.status === "warning") {
      // avertissement non bloquant (ex. troncature de contexte)
      return evt.content
        ? { ...state, lastSeq, notices: [...state.notices, `${agent}: ${evt.content}`] }
        : { ...state, lastSeq };
    }
    if (evt.status === "context") {
      return evt.content
        ? { ...state, lastSeq, contextNotes: [...state.contextNotes, evt.content] }
        : { ...state, lastSeq };
    }
    let activity: AgentActivity;
    if (evt.status === "running") activity = { state: "running", receivedAt: now };
    else if (evt.status === "skipped") activity = { state: "skipped", receivedAt: now };
    else
      activity = {
        state: "done",
        content: evt.content,
        attempts: evt.attempts,
        receivedAt: now,
      };
    return {
      ...state,
      lastSeq,
      status: state.finished ? state.status : "RUNNING",
      agents: { ...state.agents, [agent]: activity },
      reportAvailable:
        agent === "REPORTER" && evt.report_available === true ? true : state.reportAvailable,
    };
  }

  return { ...state, lastSeq };
}

/** État initial reconstruit depuis GET /result pour un job déjà terminé. */
export function stateFromResult(
  status: JobStatus,
  result: PipelineResult | null,
  error: string | null
): JobState {
  const base = { ...initialJobState, status };
  if (status !== "DONE" && status !== "FAILED") return base;
  const now = Date.now();
  const attempts = result?.attempts ?? 0;
  return {
    ...base,
    finished: true,
    result,
    error: status === "FAILED" ? (error ?? result?.error ?? null) : null,
    errorCode: status === "FAILED" ? (result?.error_code ?? null) : null,
    reportAvailable: Boolean(result?.report_pdf || result?.report_html),
    agents: result
      ? {
          PLANNER: { state: "done", content: result.plan, receivedAt: now },
          EXECUTOR: { state: "done", content: result.code, attempts, receivedAt: now },
          CRITIC:
            attempts > 0
              ? { state: "done", content: `Reviewed ${attempts} failed attempt(s).`, receivedAt: now }
              : { state: "skipped", receivedAt: now },
          REPORTER: { state: "done", content: result.summary, receivedAt: now },
        }
      : base.agents,
  };
}
