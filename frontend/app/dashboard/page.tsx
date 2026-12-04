// app/dashboard/page.tsx
"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { BarChart3, DollarSign, CheckCircle2, Clock } from "lucide-react";
import RunsTable from "@/components/RunsTable";
import { EmptyState, ErrorState, LoadingState } from "@/components/States";
import { getStats, listRuns } from "@/lib/api";
import { formatCost, formatDuration, formatPercent } from "@/lib/format";
import type { RunsPage, Stats } from "@/lib/types";

const PAGE_SIZE = 5;

function StatCard({
  label,
  value,
  icon,
  hint,
}: {
  label: string;
  value: string;
  icon: React.ReactNode;
  hint?: string;
}) {
  return (
    <div className="flex flex-col gap-3 rounded-lg border border-[var(--color-outline-variant)] bg-[var(--color-surface-container)] p-5">
      <div className="flex items-center justify-between">
        <p className="text-label-caps text-[var(--color-on-surface-variant)]">{label}</p>
        <span className="text-[var(--color-on-surface-variant)]">{icon}</span>
      </div>
      <p className="text-display-lg text-[var(--color-on-surface)]">{value}</p>
      {hint && <p className="text-body-sm text-[var(--color-on-surface-variant)]">{hint}</p>}
    </div>
  );
}

export default function DashboardPage() {
  const [offset, setOffset] = useState(0);
  const [stats, setStats] = useState<Stats | null>(null);
  const [runs, setRuns] = useState<RunsPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    Promise.all([getStats(), listRuns({ limit: PAGE_SIZE, offset })])
      .then(([s, r]) => {
        if (cancelled) return;
        setStats(s);
        setRuns(r);
        setError(null);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "Couldn't load the dashboard.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [offset, reloadKey]);

  const retry = useCallback(() => {
    setLoading(true);
    setError(null);
    setReloadKey((k) => k + 1);
  }, []);

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-headline-md text-[var(--color-on-surface)]">Dashboard</h1>
        <p className="text-body-sm mt-1 text-[var(--color-on-surface-variant)]">
          Overview of your recent analyses.
        </p>
      </div>

      {loading ? (
        <LoadingState label="Loading dashboard…" />
      ) : error || !stats || !runs ? (
        <ErrorState title="Couldn't load the dashboard" message={error ?? "Unknown error."} onRetry={retry} />
      ) : (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard label="Total Runs" value={String(stats.total_runs)} icon={<BarChart3 size={16} />} />
            <StatCard
              label="Avg. Cost"
              value={stats.avg_cost_usd === null ? "Not tracked yet" : formatCost(stats.avg_cost_usd, true)}
              icon={<DollarSign size={16} />}
            />
            <StatCard
              label="Success Rate"
              value={formatPercent(stats.success_rate)}
              icon={<CheckCircle2 size={16} />}
              hint={stats.success_rate === null ? "No finished runs yet" : undefined}
            />
            <StatCard
              label="Avg. Duration"
              value={formatDuration(stats.avg_duration_seconds)}
              icon={<Clock size={16} />}
            />
          </div>

          <div className="rounded-lg border border-[var(--color-outline-variant)] bg-[var(--color-surface-container)]">
            <div className="flex items-center justify-between border-b border-[var(--color-outline-variant)] px-5 py-3">
              <p className="text-body-sm font-semibold text-[var(--color-on-surface)]">Recent Runs</p>
              <Link href="/history" className="text-body-sm text-[var(--color-secondary)] hover:underline">
                View all
              </Link>
            </div>
            {runs.total === 0 ? (
              <EmptyState
                title="No analyses yet"
                description="Upload a dataset and describe your objective to get started."
                action={{ label: "New Analysis", href: "/new" }}
              />
            ) : (
              <RunsTable
                compact
                runs={runs.items}
                total={runs.total}
                limit={PAGE_SIZE}
                offset={offset}
                onPageChange={setOffset}
              />
            )}
          </div>
        </>
      )}
    </div>
  );
}
