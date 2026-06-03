import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis, Cell } from "recharts";
import { FiMap } from "react-icons/fi";
import { Card, Badge } from "./ui";
import type { Zone } from "../api";

export function Zones({ zones }: { zones: Zone[] }) {
  const rows = zones.map((z) => ({
    name: z.zone_name, dwell: z.total_dwell_seconds ?? 0,
    visits: z.visits, revenue: z.is_revenue_zone,
  }));
  return (
    <Card title="Zone engagement" icon={FiMap} className="col-span-2">
      <ResponsiveContainer width="100%" height={230}>
        <BarChart data={rows} margin={{ top: 6, right: 10, left: -18, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#3b2d5e" />
          <XAxis dataKey="name" tick={{ fill: "#a78bfa", fontSize: 10 }} interval={0} angle={-12} textAnchor="end" height={48} />
          <YAxis tick={{ fill: "#a78bfa", fontSize: 11 }} />
          <Tooltip contentStyle={{ background: "#1c1430", border: "1px solid #3b2d5e", borderRadius: 12 }} />
          <Bar dataKey="dwell" name="Total dwell (s)" radius={[4, 4, 0, 0]}>
            {rows.map((r, i) => <Cell key={i} fill={r.revenue ? "#7c3aed" : "#5b4b8a"} />)}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
      <div className="flex flex-wrap gap-2 mt-2">
        {zones.slice(0, 6).map((z) => (
          <div key={z.zone_id} className="text-[11px] text-white/60 flex items-center gap-1">
            <Badge tone={z.is_revenue_zone ? "brand" : "amber"}>{z.zone_type}</Badge>
            {z.zone_name} · {z.visits} visits
          </div>
        ))}
      </div>
    </Card>
  );
}
