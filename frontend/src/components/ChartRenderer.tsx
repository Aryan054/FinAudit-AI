import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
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

const STATUS_LABELS: Record<string, string> = {
  approved: "Approved",
  needs_review: "Needs Review",
  rejected: "Rejected",
  queued: "Queued",
  processing: "Processing",
  failed: "Failed",
};

const TOOLTIP_STYLE = {
  backgroundColor: "#0f172a",
  borderColor: "rgba(148,163,184,0.25)",
  borderRadius: 8,
  color: "#f1f5f9",
};

function isCurrencyMetric(key: string): boolean {
  return /amount|spend|value|tax|discrepancy|total/i.test(key) && !/count|documents/i.test(key);
}

function formatAxisTick(value: unknown, currency: boolean): string {
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value ?? "");
  if (!currency) return num.toLocaleString("en-IN");
  if (Math.abs(num) >= 100000) return `₹${(num / 100000).toFixed(1)}L`;
  if (Math.abs(num) >= 1000) return `₹${(num / 1000).toFixed(0)}k`;
  return `₹${num.toLocaleString("en-IN")}`;
}

function formatTooltipValue(value: unknown, currency: boolean): string {
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value ?? "");
  return currency ? `₹${num.toLocaleString("en-IN")}` : num.toLocaleString("en-IN");
}

function formatSeriesLabel(key: string): string {
  const labels: Record<string, string> = {
    total_amount: "Total Amount",
    total_spend: "Total Spend",
    total_tax: "Total Tax",
    total_tax_discrepancy: "Tax Discrepancy",
    tax_discrepancy: "Tax Discrepancy",
    count: "Documents",
    finding_count: "Findings",
  };
  return labels[key] || key.replace(/_/g, " ");
}

function formatXAxisTick(value: unknown, xKey: string): string {
  const str = String(value ?? "");
  if (xKey === "month" && /^\d{4}-\d{2}$/.test(str)) {
    const [y, m] = str.split("-").map(Number);
    const d = new Date(y, m - 1, 1);
    return d.toLocaleDateString("en-US", { month: "short", year: "numeric" });
  }
  if (xKey === "status") {
    return STATUS_LABELS[str] || str;
  }
  return str.length > 16 ? `${str.slice(0, 15)}…` : str;
}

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
  const currency = isCurrencyMetric(yKey);
  const seriesLabel = formatSeriesLabel(yKey);
  const angleBars = chart.type === "bar" && chart.data.length > 4;

  const pieData =
    chart.type === "pie"
      ? chart.data.map((d) => ({
          ...d,
          _displayName: formatXAxisTick(d[xKey], xKey),
        }))
      : chart.data;

  return (
    <div className="card" style={{ padding: 18 }}>
      <div style={{ fontWeight: 600, marginBottom: 14, fontSize: 14 }}>{chart.title}</div>
      <div style={{ width: "100%", height: 270 }}>
        <ResponsiveContainer>
          {chart.type === "line" ? (
            <LineChart data={chart.data} margin={{ top: 8, right: 16, left: 8, bottom: 4 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" />
              <XAxis
                dataKey={xKey}
                stroke="#94a3b8"
                fontSize={12}
                tickFormatter={(v) => formatXAxisTick(v, xKey)}
              />
              <YAxis
                stroke="#94a3b8"
                fontSize={12}
                width={72}
                tickFormatter={(v) => formatAxisTick(v, currency)}
              />
              <Tooltip
                contentStyle={TOOLTIP_STYLE}
                itemStyle={{ color: "#f1f5f9" }}
                labelFormatter={(label) => formatXAxisTick(label, xKey)}
                formatter={(val: unknown) => [formatTooltipValue(val, currency), seriesLabel]}
              />
              <Line type="monotone" dataKey={yKey} stroke="#22d3ee" strokeWidth={2.5} dot={{ r: 5 }} />
            </LineChart>
          ) : chart.type === "pie" ? (
            <PieChart>
              <Pie
                data={pieData}
                dataKey={yKey}
                nameKey="_displayName"
                cx="50%"
                cy="48%"
                outerRadius={82}
                label={({ name, value }) => `${name}: ${value}`}
              >
                {pieData.map((_, idx) => (
                  <Cell key={idx} fill={COLORS[idx % COLORS.length]} />
                ))}
              </Pie>
              <Tooltip
                contentStyle={TOOLTIP_STYLE}
                itemStyle={{ color: "#f1f5f9" }}
                formatter={(val: unknown, name: unknown) => [formatTooltipValue(val, currency), String(name)]}
              />
              <Legend wrapperStyle={{ fontSize: 12, color: "#94a3b8" }} />
            </PieChart>
          ) : (
            <BarChart data={chart.data} margin={{ top: 8, right: 16, left: 8, bottom: angleBars ? 24 : 14 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.12)" />
              <XAxis
                dataKey={xKey}
                stroke="#94a3b8"
                fontSize={11}
                interval={0}
                angle={angleBars ? -20 : 0}
                textAnchor={angleBars ? "end" : "middle"}
                height={angleBars ? 66 : 42}
                tickFormatter={(v) => formatXAxisTick(v, xKey)}
              />
              <YAxis
                stroke="#94a3b8"
                fontSize={12}
                width={72}
                tickFormatter={(v) => formatAxisTick(v, currency)}
              />
              <Tooltip
                contentStyle={TOOLTIP_STYLE}
                itemStyle={{ color: "#f1f5f9" }}
                formatter={(val: unknown) => [formatTooltipValue(val, currency), seriesLabel]}
              />
              <Bar dataKey={yKey} fill="#6366f1" radius={[6, 6, 0, 0]} />
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  );
}
