import type { MetricValue, Unit } from "./api/types";

export function fmtValue(value: number | null | undefined, unit: Unit): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "n/a";
  switch (unit) {
    case "ratio":
      return `${(value * 100).toFixed(2)}%`;
    case "currency":
      return value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    case "trades":
    case "bars":
      return Math.round(value).toLocaleString("en-US");
    default:
      return value.toFixed(2);
  }
}

export const fmtMetric = (m: MetricValue | undefined) => (m ? fmtValue(m.value, m.unit) : "n/a");
export const pct = (v: number | null | undefined, digits = 1) => (v === null || v === undefined ? "n/a" : `${(v * 100).toFixed(digits)}%`);
export const money = (v: number) => v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const day = (iso: string | null | undefined) => (iso ? iso.slice(0, 10) : "–");
/** UTC date and time, always labelled; the API stores and returns UTC. */
export const utc = (iso: string | null | undefined) => (iso ? `${iso.slice(0, 10)} ${iso.slice(11, 16)} UTC` : "–");
export const params = (p: Record<string, number>) =>
  Object.entries(p)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([k, v]) => `${k}=${v}`)
    .join(", ");

export const METRIC_LABELS: Record<string, string> = {
  total_return: "Total return",
  cagr: "CAGR",
  volatility: "Volatility (annualised)",
  sharpe: "Sharpe ratio (rf = 0)",
  sortino: "Sortino ratio",
  max_drawdown: "Max drawdown",
  max_drawdown_bars: "Longest drawdown (bars)",
  trade_count: "Trades",
  win_rate: "Win rate",
  avg_win: "Average win",
  avg_loss: "Average loss",
  expectancy: "Expectancy per trade",
  expectancy_pct: "Expectancy per trade (%)",
  profit_factor: "Profit factor",
  exposure: "Exposure (time in market)",
  max_consecutive_losses: "Longest losing streak",
  avg_bars_held: "Average bars held",
  total_costs: "Total costs paid",
  final_equity: "Final equity",
};
