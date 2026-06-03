import { FiShoppingCart } from "react-icons/fi";
import { Card } from "./ui";
import type { Overview } from "../api";

export function ConversionFunnel({ overview }: { overview: Overview }) {
  const f = overview.conversion.funnel;
  const steps = [
    { label: "Visitors", value: f.visitors, color: "#7c3aed" },
    { label: "Revenue zone", value: f.revenue_zone_visitors, color: "#9333ea" },
    { label: "Reached billing", value: f.reached_billing, color: "#a855f7" },
    { label: "Completed billing", value: f.completed_billing, color: "#c084fc" },
  ];
  const max = Math.max(1, ...steps.map((s) => s.value));

  return (
    <Card title="Conversion funnel" icon={FiShoppingCart}>
      <div className="space-y-2">
        {steps.map((s) => (
          <div key={s.label}>
            <div className="flex justify-between text-xs text-white/60 mb-0.5">
              <span>{s.label}</span><span className="text-white font-semibold">{s.value}</span>
            </div>
            <div className="h-3 rounded-full bg-ink-600 overflow-hidden">
              <div className="h-full rounded-full transition-all"
                   style={{ width: `${(s.value / max) * 100}%`, background: s.color }} />
            </div>
          </div>
        ))}
      </div>
      {overview.conversion.note && (
        <p className="text-[11px] text-amber-300/80 mt-3 leading-snug">⚠️ {overview.conversion.note}</p>
      )}
    </Card>
  );
}
