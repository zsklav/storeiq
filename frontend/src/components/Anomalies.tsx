import { FiAlertTriangle, FiAlertCircle, FiInfo } from "react-icons/fi";
import { Card, Badge } from "./ui";
import type { Alert } from "../api";

const ICON = {
  critical: FiAlertTriangle,
  warning: FiAlertCircle,
  info: FiInfo,
} as const;
const TONE = { critical: "red", warning: "amber", info: "brand" } as const;
const BORDER = {
  critical: "border-l-red-500",
  warning: "border-l-amber-500",
  info: "border-l-brand-500",
} as const;

export function Anomalies({ alerts, byType }: { alerts: Alert[]; byType: Record<string, number> }) {
  return (
    <Card title="Anomaly alerts" icon={FiAlertTriangle} className="col-span-2">
      <div className="flex flex-wrap gap-2 mb-3">
        {Object.entries(byType).map(([t, n]) => (
          <Badge key={t}>{t.replace(/_/g, " ")} · {n}</Badge>
        ))}
        {alerts.length === 0 && <span className="text-white/40 text-sm">No anomalies detected.</span>}
      </div>
      <div className="space-y-2 max-h-72 overflow-y-auto scroll-thin pr-1">
        {alerts.map((a) => {
          const Icon = ICON[a.severity];
          return (
            <div key={a.alert_id}
                 className={`flex items-start gap-3 bg-ink-600/60 border-l-4 ${BORDER[a.severity]} rounded-lg px-3 py-2`}>
              <Icon className={`mt-0.5 shrink-0 ${a.severity === "critical" ? "text-red-400" : a.severity === "warning" ? "text-amber-400" : "text-brand-400"}`} />
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <Badge tone={TONE[a.severity]}>{a.severity}</Badge>
                  <span className="text-xs text-brand-300">{a.type.replace(/_/g, " ")}</span>
                </div>
                <p className="text-sm text-white/85 leading-snug mt-0.5">{a.message}</p>
              </div>
            </div>
          );
        })}
      </div>
    </Card>
  );
}
