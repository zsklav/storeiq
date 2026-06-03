import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip, Bar, BarChart, XAxis, YAxis } from "recharts";
import { FiUsers } from "react-icons/fi";
import { Card } from "./ui";

const GENDER_COLORS: Record<string, string> = { F: "#c084fc", M: "#7c3aed", U: "#5b4b8a" };

export function Demographics({
  gender, age,
}: {
  gender: { gender: string; n: number }[];
  age: { age_bucket: string; n: number }[];
}) {
  return (
    <Card title="Demographics" icon={FiUsers}>
      <div className="grid grid-cols-2 gap-2">
        <ResponsiveContainer width="100%" height={170}>
          <PieChart>
            <Pie data={gender} dataKey="n" nameKey="gender" innerRadius={36} outerRadius={64} paddingAngle={3}>
              {gender.map((g) => <Cell key={g.gender} fill={GENDER_COLORS[g.gender] ?? "#5b4b8a"} />)}
            </Pie>
            <Tooltip contentStyle={{ background: "#1c1430", border: "1px solid #3b2d5e", borderRadius: 12 }} />
          </PieChart>
        </ResponsiveContainer>
        <ResponsiveContainer width="100%" height={170}>
          <BarChart data={age} margin={{ top: 6, right: 6, left: -22, bottom: 0 }}>
            <XAxis dataKey="age_bucket" tick={{ fill: "#a78bfa", fontSize: 10 }} />
            <YAxis tick={{ fill: "#a78bfa", fontSize: 10 }} />
            <Tooltip contentStyle={{ background: "#1c1430", border: "1px solid #3b2d5e", borderRadius: 12 }} />
            <Bar dataKey="n" fill="#7c3aed" radius={[3, 3, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <div className="flex gap-3 justify-center text-[11px] text-white/50 mt-1">
        <span><b className="text-brand-300">F</b> female</span>
        <span><b className="text-brand-300">M</b> male</span>
        <span><b className="text-brand-300">U</b> unknown</span>
      </div>
    </Card>
  );
}
