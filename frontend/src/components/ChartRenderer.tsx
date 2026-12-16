import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ChartSpec } from "../types";

const COLORS = ["#6366f1", "#22d3ee", "#10b981", "#f59e0b", "#f43f5e", "#a855f7"];

export function ChartRenderer({ chart }: { chart: ChartSpec }) {
  if (!chart.data || chart.data.length === 0) {
    return (
      <div className="card" style={{ padding: 16 }}>
        <div style={{ fontWeight: 600, marginBottom: 6 }}>{chart.title}</div>
        <div style={{ color: "var(--text-secondary)", fontSize: 13 }}>No chart data points returned.</div>
      </div>
    );
  }

  const xKey = chart.x_key || Object.keys(chart.data[0])[0];
  const yKey = chart.y_key || Object.keys(chart.data[0])[1] || xKey;

  return (
    <div className="card" style={{ padding: 18 }}>
      <div style={{ fontWeight: 600, marginBottom: 14, fontSize: 14 }}>{chart.title}</div>
      <div style={{ width: "100%", height: 260 }}>
        <ResponsiveContainer>
          {chart.type === "line" ? (
            <LineChart data={chart.data}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" />
              <XAxis dataKey={xKey} stroke="#94a3b8" fontSize={12} />
              <YAxis stroke="#94a3b8" fontSize={12} />
              <Tooltip
                contentStyle={{
                  backgroundColor: "#0f172a",
                  borderColor: "rgba(148,163,184,0.25)",
                  borderRadius: 8,
                }}
              />
              <Line type="monotone" dataKey={yKey} stroke="#22d3ee" strokeWidth={2.5} dot={{ r: 4 }} />
            </LineChart>
          ) : chart.type === "pie" ? (
            <PieChart>
              <Pie data={chart.data} dataKey={yKey} nameKey={xKey} outerRadius={90} label>
                {chart.data.map((_, idx) => (
                  <Cell key={idx} fill={COLORS[idx % COLORS.length]} />
                ))}
              </Pie>
              <Tooltip />
            </PieChart>
          ) : (
            <BarChart data={chart.data}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" />
              <XAxis dataKey={xKey} stroke="#94a3b8" fontSize={12} />
              <YAxis stroke="#94a3b8" fontSize={12} />
              <Tooltip
                contentStyle={{
                  backgroundColor: "#0f172a",
                  borderColor: "rgba(148,163,184,0.25)",
                  borderRadius: 8,
                }}
              />
              <Bar dataKey={yKey} fill="#6366f1" radius={[6, 6, 0, 0]} />
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  );
}

