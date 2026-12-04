"use client";

import { useCallback, useEffect, useState } from "react";
import RunsTable from "@/components/RunsTable";
import { EmptyState, ErrorState, LoadingState } from "@/components/States";
import { listRuns } from "@/lib/api";
import type { RunsPage, RunStatusFilter } from "@/lib/types";

const PAGE_SIZE = 20;
const FILTERS: { label: string; value: RunStatusFilter | undefined }[] = [
  { label: "All", value: undefined },
  { label: "DONE", value: "DONE" },
  { label: "FAILED", value: "FAILED" },
  { label: "RUNNING", value: "RUNNING" },
];

export default function HistoryPage() {
  const [status, setStatus] = useState<RunStatusFilter | undefined>(undefined);
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<RunsPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    listRuns({ limit: PAGE_SIZE, offset, status })
      .then((r) => {
        if (cancelled) return;
        setData(r);
        setError(null);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "Couldn't load runs.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [status, offset, reloadKey]);

  const retry = useCallback(() => {
    setLoading(true);
    setError(null);
    setReloadKey((k) => k + 1);
  }, []);

  function selectFilter(value: RunStatusFilter | undefined) {
    setLoading(true);
    setOffset(0);
    setStatus(value);
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-headline-md text-[var(--color-on-surface)]">History</h1>
        <p className="text-body-sm mt-1 text-[var(--color-on-surface-variant)]">
          All analyses, most recent first.
        </p>
      </div>

      <div className="flex gap-2" role="group" aria-label="Filter by status">
        {FILTERS.map((f) => {
          const active = f.value === status;
          return (
            <button
              key={f.label}
              type="button"
              aria-pressed={active}
              onClick={() => selectFilter(f.value)}
              className={`text-label-caps rounded-full border px-3 py-1 transition-colors ${
                active
                  ? "border-[var(--color-secondary)] bg-[var(--color-surface-container-high)] text-[var(--color-on-surface)]"
                  : "border-[var(--color-outline-variant)] text-[var(--color-on-surface-variant)] hover:border-[var(--color-outline)]"
              }`}
            >
              {f.label}
            </button>
          );
        })}
      </div>

      <div className="rounded-lg border border-[var(--color-outline-variant)] bg-[var(--color-surface-container)]">
        {loading ? (
          <LoadingState label="Loading runs…" />
        ) : error || !data ? (
          <div className="p-4">
            <ErrorState title="Couldn't load runs" message={error ?? "Unknown error."} onRetry={retry} />
          </div>
        ) : data.total === 0 ? (
          <EmptyState
            title={status ? `No ${status} runs` : "No analyses yet"}
            description={status ? "Try another filter." : "Upload a dataset to start your first analysis."}
            action={status ? undefined : { label: "New Analysis", href: "/new" }}
          />
        ) : (
          <RunsTable
            runs={data.items}
            total={data.total}
            limit={PAGE_SIZE}
            offset={offset}
            onPageChange={(o) => {
              setLoading(true);
              setOffset(o);
            }}
          />
        )}
      </div>
    </div>
  );
}
