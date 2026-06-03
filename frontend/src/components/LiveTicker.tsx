import { FiActivity } from "react-icons/fi";
import { Card } from "./ui";
import type { RecentEvent } from "../api";

const ICON: Record<string, string> = {
  entry: "🟢", exit: "⚪", zone_entered: "🟣", zone_exited: "🟪",
  queue_completed: "🧾", queue_abandoned: "🚫",
};

export function LiveTicker({ events }: { events: RecentEvent[] }) {
  return (
    <Card title="Live event stream" icon={FiActivity}>
      <div className="space-y-1.5 max-h-72 overflow-y-auto scroll-thin pr-1">
        {events.map((e, i) => (
          <div key={i} className="flex items-center gap-2 text-xs">
            <span>{ICON[e.event_type] ?? "•"}</span>
            <span className="text-white/40 font-mono">{String(e.ts).slice(11, 19)}</span>
            <span className="text-white/80">{e.event_type.replace(/_/g, " ")}</span>
            <span className="text-brand-300 truncate">{e.zone_name || e.camera_id}</span>
          </div>
        ))}
        {events.length === 0 && <span className="text-white/40 text-sm">Waiting for events…</span>}
      </div>
    </Card>
  );
}
