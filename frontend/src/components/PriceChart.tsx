import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { day, money } from "../format";

interface Props { data: { ts: string; value: number }[]; label: string; color?: string; height?: number }

export default function PriceChart({ data, label, color = "#3b82f6", height = 320 }: Props) {
  const id = `g-${label.replace(/\W/g, "")}`;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ top: 8, right: 8, left: 8, bottom: 0 }}>
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity={0.25} />
            <stop offset="100%" stopColor={color} stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke="var(--grid)" vertical={false} />
        <XAxis dataKey="ts" tickFormatter={day} minTickGap={40} stroke="var(--muted)" fontSize={12} />
        <YAxis domain={["auto", "auto"]} tickFormatter={(v) => money(v)} width={90} stroke="var(--muted)" fontSize={12} />
        <Tooltip labelFormatter={(l) => day(String(l))} formatter={(v) => [money(Number(v)), label]}
          contentStyle={{ background: "var(--panel)", border: "1px solid var(--border)" }} />
        <Area type="monotone" dataKey="value" stroke={color} strokeWidth={2} fill={`url(#${id})`} isAnimationActive={false} />
      </AreaChart>
    </ResponsiveContainer>
  );
}
