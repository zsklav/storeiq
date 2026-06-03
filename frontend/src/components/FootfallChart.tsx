import {
  Bar, BarChart, CartesianGrid, Legend, Line, ComposedChart,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { FiTrendingUp } from "react-icons/fi";
import { Card } from "./ui";
import type { FootfallPoint } from "../api";

const fmt = (b: string) => b?.slice(11, 16);

export function FootfallChart({ data }: { data: FootfallPoint[] }) {
  let occ = 0;
  const rows = data.map((d) => {
    occ += d.entries - d.exits;
    return { t: fmt(d.bucket), entries: d.entries, exits: d.exits, occupancy: occ };
  });

  return (
    <Card title="Footfall & occupancy" icon={FiTrendingUp} className="col-span-2">
      <ResponsiveContainer width="100%" height={280}>
        <ComposedChart data={rows} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#3b2d5e" />
          <XAxis dataKey="t" tick={{ fill: "#a78bfa", fontSize: 11 }} interval="preserveStartEnd" />
          <YAxis tick={{ fill: "#a78bfa", fontSize: 11 }} />
          <Tooltip contentStyle={{ background: "#1c1430", border: "1px solid #3b2d5e", borderRadius: 12 }} />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          <Bar dataKey="entries" name="Entries" fill="#7c3aed" radius={[3, 3, 0, 0]} />
          <Bar dataKey="exits" name="Exits" fill="#5b4b8a" radius={[3, 3, 0, 0]} />
          <Line dataKey="occupancy" name="Occupancy" stroke="#f472b6" strokeWidth={2} dot={false} />
        </ComposedChart>
      </ResponsiveContainer>
    </Card>
  );
}
