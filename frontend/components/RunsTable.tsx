import Link from "next/link";
import { Download } from "lucide-react";
import StatusBadge from "@/components/StatusBadge";
import { reportPdfUrl } from "@/lib/api";
import { formatCost, formatDate, formatDuration, formatTokens } from "@/lib/format";
import type { RunSummary } from "@/lib/types";

interface Props {
  runs: RunSummary[];
  total: number;
  limit: number;
  offset: number;
  onPageChange: (offset: number) => void;
  compact?: boolean;
}

const TH = "text-label-caps px-5 py-3 text-left text-[var(--color-on-surface-variant)]";
const MUTED = "text-code-md text-[var(--color-on-surface-variant)]";

function Actions({ run }: { run: RunSummary }) {
  const link = "text-body-sm text-[var(--color-secondary)] hover:underline";
  if (run.status === "DONE" && run.has_report) {
    return (
      <a
        href={reportPdfUrl(run.job_id, true)}
        title="Download report"
        className="inline-flex items-center gap-1 text-[var(--color-on-surface-variant)] hover:text-[var(--color-on-surface)]"
      >
        <Download size={16} />
        <span className="text-body-sm">Download</span>
      </a>
    );
  }
  if (run.status === "RUNNING" || run.status === "PENDING") {
    return <Link href={`/run/${run.job_id}`} className={link}>Watch</Link>;
  }
  if (run.status === "FAILED") {
    return <Link href={`/history/${run.job_id}`} className={link}>Details</Link>;
  }
  return <span className="text-body-sm text-[var(--color-on-surface-variant)]">—</span>;
}

export default function RunsTable({ runs, total, limit, offset, onPageChange, compact }: Props) {
  const first = total === 0 ? 0 : offset + 1;
  const last = Math.min(offset + limit, total);

  return (
    <div>
      <div className="overflow-x-auto">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[var(--color-outline-variant)]">
              <th className={TH}>Objective</th>
              {!compact && <th className={TH}>Source</th>}
              <th className={TH}>Status</th>
              {!compact && <th className={TH}>Started</th>}
              <th className={TH}>Duration</th>
              <th className={TH}>Tokens</th>
              <th className={TH}>Cost</th>
              <th className={TH}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((run, i) => {
              const href =
                run.status === "DONE" || run.status === "FAILED"
                  ? `/history/${run.job_id}`
                  : `/run/${run.job_id}`;
              return (
                <tr key={run.job_id} className={i % 2 === 1 ? "bg-[var(--color-surface-container-low)]" : ""}>
                  <td className="max-w-xs px-5 py-3">
                    <Link
                      href={href}
                      className="text-body-sm line-clamp-2 text-[var(--color-on-surface)] hover:text-[var(--color-secondary)]"
                    >
                      {run.objective}
                    </Link>
                  </td>
                  {!compact && (
                    <td className="px-5 py-3">
                      <span className={MUTED}>{run.source_file}</span>
                    </td>
                  )}
                  <td className="px-5 py-3"><StatusBadge status={run.status} /></td>
                  {!compact && (
                    <td className="px-5 py-3"><span className={MUTED}>{formatDate(run.started_at)}</span></td>
                  )}
                  <td className="px-5 py-3"><span className={MUTED}>{formatDuration(run.duration_seconds)}</span></td>
                  <td className="px-5 py-3">
                    <span className={MUTED}>{run.total_tokens === null ? "—" : formatTokens(run.total_tokens)}</span>
                  </td>
                  <td className="px-5 py-3">
                    <span className={MUTED}>{run.cost_usd === null ? "—" : formatCost(run.cost_usd, true)}</span>
                  </td>
                  <td className="px-5 py-3"><Actions run={run} /></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="flex items-center justify-between border-t border-[var(--color-outline-variant)] px-5 py-3">
        <p className="text-body-sm text-[var(--color-on-surface-variant)]">
          Showing {first} to {last} of {total} entries
        </p>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={offset <= 0}
            onClick={() => onPageChange(Math.max(0, offset - limit))}
            className="text-body-sm rounded border border-[var(--color-outline-variant)] px-3 py-1 text-[var(--color-on-surface)] disabled:cursor-not-allowed disabled:opacity-40"
          >
            Previous
          </button>
          <button
            type="button"
            disabled={offset + limit >= total}
            onClick={() => onPageChange(offset + limit)}
            className="text-body-sm rounded border border-[var(--color-outline-variant)] px-3 py-1 text-[var(--color-on-surface)] disabled:cursor-not-allowed disabled:opacity-40"
          >
            Next
          </button>
        </div>
      </div>
    </div>
  );
}
