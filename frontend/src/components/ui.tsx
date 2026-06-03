import type { ReactNode } from "react";
import type { IconType } from "react-icons";

export function Card({ title, icon: Icon, children, className = "" }: {
  title?: string; icon?: IconType; children: ReactNode; className?: string;
}) {
  return (
    <div className={`rounded-2xl bg-ink-700/70 border border-ink-500/60 backdrop-blur p-5 ${className}`}>
      {title && (
        <div className="flex items-center gap-2 mb-3 text-brand-300">
          {Icon && <Icon className="text-lg" />}
          <h3 className="text-sm font-semibold tracking-wide uppercase">{title}</h3>
        </div>
      )}
      {children}
    </div>
  );
}

export function Kpi({ icon: Icon, label, value, sub, accent = "text-white" }: {
  icon: IconType; label: string; value: ReactNode; sub?: string; accent?: string;
}) {
  return (
    <div className="rounded-2xl bg-ink-700/70 border border-ink-500/60 p-5 flex items-center gap-4">
      <div className="rounded-xl bg-brand-600/20 text-brand-300 p-3 text-2xl">
        <Icon />
      </div>
      <div>
        <div className={`text-3xl font-bold leading-none ${accent}`}>{value}</div>
        <div className="text-xs text-brand-300/80 mt-1">{label}</div>
        {sub && <div className="text-[11px] text-white/40 mt-0.5">{sub}</div>}
      </div>
    </div>
  );
}

export function Badge({ children, tone = "brand" }: { children: ReactNode; tone?: "brand" | "green" | "red" | "amber" }) {
  const tones: Record<string, string> = {
    brand: "bg-brand-600/20 text-brand-300",
    green: "bg-emerald-500/15 text-emerald-300",
    red: "bg-red-500/15 text-red-300",
    amber: "bg-amber-500/15 text-amber-300",
  };
  return <span className={`text-[11px] px-2 py-0.5 rounded-full ${tones[tone]}`}>{children}</span>;
}
