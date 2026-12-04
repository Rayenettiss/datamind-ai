// app/history/[job_id]/page.tsx
"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Download, FileText, Code2, Clock, Database, Target, Users, AlertCircle } from "lucide-react";
import { ApiError, getReport, getRunLogs, reportHtmlUrl, reportPdfUrl } from "@/lib/api";
import StatusBadge from "@/components/StatusBadge";
import RiskFactorsTable from "@/components/RiskFactorsTable";
import { ErrorState, LoadingState } from "@/components/States";
import { formatCost, formatDate, formatDuration, formatTokens } from "@/lib/format";
import type { ReportResponse, RunLogsResponse } from "@/lib/types";

const AGENT_COLORS: Record<string, string> = {
  PLANNER: "var(--color-agent-planner)",
  EXECUTOR: "var(--color-agent-executor)",
  CRITIC: "var(--color-agent-critic)",
  REPORTER: "var(--color-agent-reporter)",
};

function DetailRow({ icon, label, value }: { icon: React.ReactNode; label: string; value: React.ReactNode }) {
  return (
    <div className="flex items-start gap-3 py-3">
      <span className="mt-0.5 text-[var(--color-on-surface-variant)]">{icon}</span>
      <div>
        <p className="text-label-caps text-[var(--color-on-surface-variant)]">{label}</p>
        <p className="text-body-sm mt-0.5 text-[var(--color-on-surface)]">{value}</p>
      </div>
    </div>
  );
}

export default function ReportPreviewPage() {
  const params = useParams<{ job_id: string }>();
  const jobId = params.job_id;

  const [data, setData] = useState<RunLogsResponse | null>(null);
  const [report, setReport] = useState<ReportResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    if (!jobId) return;
    let cancelled = false;
    Promise.all([getRunLogs(jobId), getReport(jobId)])
      .then(([logs, rep]) => {
        if (cancelled) return;
        setData(logs);
        setReport(rep);
        setError(null);
      })
      .catch((e) => {
        if (cancelled) return;
        setError(
          e instanceof ApiError && e.status === 404
            ? "No record found for this run."
            : e instanceof Error
              ? e.message
              : "Couldn't reach the backend."
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [jobId, reloadKey]);

  const retry = useCallback(() => {
    setLoading(true);
    setError(null);
    setReloadKey((k) => k + 1);
  }, []);

  if (loading) return <LoadingState label="Loading report…" />;
  if (error || !data || !report) {
    return <ErrorState title="Couldn't load this report" message={error ?? "Unknown error."} onRetry={retry} />;
  }

  const { run, logs } = data;
  const title = report.report?.title ?? run.objective;
  const shortTitle = title.length > 60 ? title.slice(0, 60) + "…" : title;
  const hasPdf = Boolean(report.pdf_url);
  const hasHtml = !hasPdf && Boolean(report.html_url);
  const summary = report.report?.executive_summary ?? run.final_result?.summary;
  const durationSec =
    run.ended_at ? (new Date(run.ended_at).getTime() - new Date(run.started_at).getTime()) / 1000 : null;
  const warnings = [...report.warnings];

  return (
    <div className="flex flex-col gap-6">
      <div className="text-body-sm flex items-center gap-1 text-[var(--color-on-surface-variant)]">
        <Link href="/history" className="hover:text-[var(--color-on-surface)]">History</Link>
        <span>/</span>
        <span className="text-[var(--color-on-surface)]">{shortTitle}.pdf</span>
      </div>

      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <h1 className="text-headline-md text-[var(--color-on-surface)]">Report</h1>
          <StatusBadge status={run.status} />
        </div>
        {hasPdf ? (
          <a
            href={reportPdfUrl(jobId, true)}
            className="text-body-sm flex items-center gap-2 rounded bg-[var(--color-primary-container)] px-4 py-2 font-semibold text-[var(--color-on-primary-container)] hover:opacity-90"
          >
            <Download size={16} />
            Download PDF
          </a>
        ) : (
          <button
            type="button"
            disabled
            title="No PDF is available for this run"
            className="text-body-sm flex items-center gap-2 rounded bg-[var(--color-primary-container)] px-4 py-2 font-semibold text-[var(--color-on-primary-container)] opacity-40 disabled:cursor-not-allowed"
          >
            <Download size={16} />
            Download PDF
          </button>
        )}
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[3fr_2fr]">
        <div className="flex flex-col gap-4">
          <div className="rounded-lg border border-[var(--color-outline-variant)] bg-[var(--color-surface-container)]">
            <div className="flex items-center gap-2 border-b border-[var(--color-outline-variant)] px-4 py-3">
              <FileText size={16} className="text-[var(--color-on-surface-variant)]" />
              <p className="text-body-sm font-semibold text-[var(--color-on-surface)]">Report preview</p>
            </div>
            {hasPdf ? (
              <iframe
                src={reportPdfUrl(jobId)}
                title="Report PDF"
                className="h-[80vh] w-full bg-[var(--color-surface-container-lowest)]"
              />
            ) : hasHtml ? (
              <>
                <p className="text-body-sm px-4 py-2 text-[var(--color-agent-critic)]">
                  PDF rendering unavailable on the server — HTML version shown.
                </p>
                <iframe
                  src={reportHtmlUrl(jobId)}
                  title="Report HTML"
                  className="h-[80vh] w-full bg-white"
                />
              </>
            ) : (
              <div className="p-5">
                {summary && (
                  <p className="text-body-sm whitespace-pre-wrap text-[var(--color-on-surface)]">{summary}</p>
                )}
                {run.status === "FAILED" && (
                  <div className="mt-4 flex items-start gap-2">
                    <AlertCircle size={16} className="mt-0.5 shrink-0 text-[var(--color-error)]" />
                    <div>
                      {run.error_code && (
                        <p className="text-code-md text-[var(--color-error)]">{run.error_code}</p>
                      )}
                      <p className="text-body-sm text-[var(--color-on-surface-variant)]">
                        {run.final_result?.error ?? "This run failed before producing a report."}
                      </p>
                    </div>
                  </div>
                )}
                {!summary && run.status !== "FAILED" && (
                  <p className="text-body-sm text-[var(--color-on-surface-variant)]">
                    No report available for this run.
                  </p>
                )}
              </div>
            )}
            {warnings.length > 0 && (
              <ul className="border-t border-[var(--color-outline-variant)] px-4 py-3">
                {warnings.map((w, i) => (
                  <li key={i} className="text-body-sm text-[var(--color-on-surface-variant)]">{w}</li>
                ))}
              </ul>
            )}
          </div>

          <div className="rounded-lg border border-[var(--color-outline-variant)] bg-[var(--color-surface-container)]">
            <div className="border-b border-[var(--color-outline-variant)] px-5 py-3">
              <p className="text-body-sm font-semibold text-[var(--color-on-surface)]">Risk Factors</p>
            </div>
            <RiskFactorsTable factors={report.report?.risk_factors ?? []} />
          </div>
        </div>

        <div className="self-start rounded-lg border border-[var(--color-outline-variant)] bg-[var(--color-surface-container)]">
          <div className="border-b border-[var(--color-outline-variant)] px-4 py-3">
            <p className="text-body-sm font-semibold text-[var(--color-on-surface)]">Analysis Details</p>
          </div>

          <div className="divide-y divide-[var(--color-outline-variant)] px-4">
            <DetailRow icon={<Database size={15} />} label="Source File" value={run.source_file} />
            <DetailRow icon={<Target size={15} />} label="Primary Goal" value={run.objective} />
            <DetailRow icon={<Clock size={15} />} label="Duration" value={formatDuration(durationSec)} />
            <DetailRow icon={<Code2 size={15} />} label="Total Tokens" value={formatTokens(run.total_tokens)} />
            <DetailRow
              icon={<Code2 size={15} />}
              label="Compute Cost"
              value={
                run.cost_usd === null
                  ? "Not tracked yet"
                  : `${formatCost(run.cost_usd)}${run.tokens_source === "estimated" ? " (estimated)" : ""}`
              }
            />
          </div>

          <div className="border-t border-[var(--color-outline-variant)] px-4 py-3">
            <div className="mb-3 flex items-center gap-2">
              <Users size={15} className="text-[var(--color-on-surface-variant)]" />
              <p className="text-label-caps text-[var(--color-on-surface-variant)]">Agents Engaged</p>
            </div>

            {logs.length === 0 ? (
              <p className="text-body-sm text-[var(--color-on-surface-variant)]">
                No agent activity recorded for this run.
              </p>
            ) : (
              <div className="flex flex-col gap-2">
                {logs.map((log) => {
                  const color = AGENT_COLORS[log.agent_name] ?? "var(--color-outline)";
                  const extras = [
                    log.duration_ms !== null && log.duration_ms !== undefined
                      ? `${(log.duration_ms / 1000).toFixed(1)}s`
                      : null,
                    log.tokens_used !== null && log.tokens_used !== undefined
                      ? `${formatTokens(log.tokens_used)} tok`
                      : null,
                  ].filter(Boolean);
                  return (
                    <div
                      key={log.id}
                      className="flex items-center justify-between gap-2 rounded border border-[var(--color-outline-variant)] bg-[var(--color-surface-container-low)] px-3 py-2"
                    >
                      <span
                        className="text-label-caps rounded px-2 py-0.5"
                        style={{ backgroundColor: `${color}1A`, color }}
                      >
                        {log.agent_name}
                      </span>
                      <span className="text-body-sm text-right text-[var(--color-on-surface-variant)]">
                        {log.message_type === "skipped" ? "Skipped" : formatDate(log.created_at)}
                        {extras.length > 0 && ` · ${extras.join(" · ")}`}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
