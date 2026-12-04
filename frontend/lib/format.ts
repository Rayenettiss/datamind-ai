export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return "—";
  const total = Math.max(0, Math.round(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return [h, m, s].map((n) => String(n).padStart(2, "0")).join(":");
}

export function formatCost(
  usd: number | null | undefined,
  estimated = false
): string {
  if (usd === null || usd === undefined) return "Not tracked yet";
  const digits = 4;
  return `$${usd.toFixed(digits)}${estimated ? " est." : ""}`;
}

export function formatTokens(n: number | null | undefined): string {
  if (n === null || n === undefined) return "Not tracked yet";
  return n.toLocaleString("en-US");
}

export function formatPercent(rate: number | null | undefined): string {
  if (rate === null || rate === undefined) return "—";
  // success_rate est une fraction 0..1
  return `${Math.round(rate * 100)}%`;
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString();
}
