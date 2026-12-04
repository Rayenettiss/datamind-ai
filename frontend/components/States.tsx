import Link from "next/link";
import { AlertCircle, Inbox, Loader2 } from "lucide-react";

export function LoadingState({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex h-48 items-center justify-center gap-2">
      <Loader2 size={18} className="animate-spin text-[var(--color-secondary)]" />
      <p className="text-body-sm text-[var(--color-on-surface-variant)]">{label}</p>
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description?: string;
  action?: { label: string; href: string };
}) {
  return (
    <div className="flex flex-col items-center gap-2 px-6 py-12 text-center">
      <Inbox size={28} className="text-[var(--color-on-surface-variant)]" />
      <p className="text-body-md font-semibold text-[var(--color-on-surface)]">{title}</p>
      {description && (
        <p className="text-body-sm text-[var(--color-on-surface-variant)]">{description}</p>
      )}
      {action && (
        <Link
          href={action.href}
          className="text-body-sm mt-2 rounded bg-[var(--color-primary-container)] px-4 py-2 font-semibold text-[var(--color-on-primary-container)] hover:opacity-90"
        >
          {action.label}
        </Link>
      )}
    </div>
  );
}

export function ErrorState({
  title = "Something went wrong",
  message,
  onRetry,
}: {
  title?: string;
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div className="flex items-start gap-2 rounded-lg border border-[var(--color-error-container)] bg-[var(--color-error-soft)] p-4">
      <AlertCircle size={18} className="mt-0.5 shrink-0 text-[var(--color-error)]" />
      <div className="flex-1">
        <p className="text-body-md font-semibold text-[var(--color-error)]">{title}</p>
        <p className="text-body-sm mt-1 text-[var(--color-on-surface-variant)]">{message}</p>
      </div>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="text-body-sm rounded border border-[var(--color-outline-variant)] px-3 py-1 text-[var(--color-on-surface)] hover:bg-[var(--color-surface-container)]"
        >
          Retry
        </button>
      )}
    </div>
  );
}
