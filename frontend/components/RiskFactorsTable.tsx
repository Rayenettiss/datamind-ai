import type { ImpactKind, RiskFactor } from "@/lib/types";

const IMPACT: Record<ImpactKind, { label: string; color: string }> = {
  negative: { label: "Risk", color: "var(--color-impact-negative)" },
  positive: { label: "Favorable", color: "var(--color-impact-positive)" },
  neutral: { label: "Watch", color: "var(--color-impact-neutral)" },
};

export default function RiskFactorsTable({ factors }: { factors: RiskFactor[] }) {
  if (factors.length === 0) {
    return (
      <p className="text-body-sm px-5 py-4 text-[var(--color-on-surface-variant)]">
        No risk factors reported.
      </p>
    );
  }
  return (
    <table className="w-full">
      <thead>
        <tr className="border-b border-[var(--color-outline-variant)]">
          <th className="text-label-caps px-5 py-3 text-left text-[var(--color-on-surface-variant)]">Factor</th>
          <th className="text-label-caps px-5 py-3 text-left text-[var(--color-on-surface-variant)]">Description</th>
          <th className="text-label-caps px-5 py-3 text-left text-[var(--color-on-surface-variant)]">Impact</th>
        </tr>
      </thead>
      <tbody>
        {factors.map((f, i) => {
          const { label, color } = IMPACT[f.impact] ?? IMPACT.neutral;
          return (
            <tr key={i} className={i % 2 === 1 ? "bg-[var(--color-surface-container-low)]" : ""}>
              <td className="text-body-sm px-5 py-3 align-top font-semibold text-[var(--color-on-surface)]">
                {f.factor}
              </td>
              <td className="text-body-sm px-5 py-3 align-top text-[var(--color-on-surface-variant)]">
                {f.description}
              </td>
              <td className="px-5 py-3 align-top">
                <span
                  className="text-label-caps inline-block rounded-full px-2.5 py-1"
                  style={{ backgroundColor: `${color}1A`, color }}
                >
                  {label}
                </span>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
