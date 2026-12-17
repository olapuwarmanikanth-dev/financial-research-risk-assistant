import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import App from "../App";
import { SeriesChart } from "../charts/SeriesChart";
import { rangeTicks } from "../charts/useWidth";
import { fmtValue, params } from "../format";

const SOURCE = {
  source_id: 2, symbol: "SYNTH-DIRTY", is_synthetic: true, license_note: "Synthetic", file_name: "SYNTH-DIRTY_1d.csv",
  file_sha256: "ab".repeat(32), timeframe: "1d", source_timezone: "America/New_York",
  timezone_conversion: "naive timestamps interpreted as America/New_York; converted to UTC", rows_read: 261, bars_loaded: 251,
  first_bar: "2024-01-01T14:30:00+00:00", last_bar: "2024-12-31T14:30:00+00:00", processing_version: "1",
  imported_at: "2026-12-17T10:00:00Z", quality_run_id: 2, is_current: true,
};

const QUALITY = {
  quality_run_id: 2, source_id: 2, created_at: "2026-12-17T10:00:00Z", processing_version: "1", file_name: "SYNTH-DIRTY_1d.csv", symbol: "SYNTH-DIRTY",
  summary: { rows_read: 261, bars_loaded: 251, rejected: 10, warnings: 2, gaps: 9, missing_bars: 11, timezone_conversion: SOURCE.timezone_conversion, source_timezone: "America/New_York", calendar: "weekdays", first_bar_utc: null, last_bar_utc: null, issues_by_rule: {} },
  issues: [
    { rule: "impossible_ohlc", severity: "rejected", row: 61, timestamp: "2024-03-26 09:30:00", detail: "high/low do not bound open and close" },
    { rule: "zero_volume", severity: "warning", row: 101, timestamp: "2024-05-21 09:30:00", detail: "volume is zero (kept)" },
  ],
  gaps: [{ after: "2024-02-23T14:30:00+00:00", before: "2024-02-29T14:30:00+00:00", missing_bars: 3 }],
};

const mv = (value: number | null, unit = "ratio") => ({ value, unit });
const RUN = {
  run_id: 7, symbol: "SYNTH-A", is_synthetic: true, license_note: "Synthetic", timeframe: "1d", strategy: "sma_cross",
  params: { fast: 20, slow: 100 }, description: "Enter when SMA(fast) crosses above SMA(slow).",
  assumptions: { initial_capital: 100000, commission_bps: 1, spread_bps: 5, slippage_bps: 2, sizing: "fixed_fraction", fraction: 1, risk_per_trade: 0.01, max_leverage: 1, stop_loss_pct: null, take_profit_pct: null, periods_per_year: 252, execution: "signal at close of bar t, fill at open of bar t+1", same_bar_priority: "stop before target", mode: "research only - no orders are sent anywhere" },
  period_start: "2016-01-04T14:30:00+00:00", period_end: "2025-12-31T14:30:00+00:00", source_id: 1, file_name: "SYNTH-A_1d.csv",
  file_sha256: "cd".repeat(32), source_timezone: "America/New_York", bars_sha256: "ef".repeat(32), code_version: "0.1.0", processing_version: "1",
  warnings: ["Only 16 trades: too few to judge the hypothesis; results may be chance."], notes: [], created_at: "2026-12-17T10:00:00Z",
  metrics: {
    strategy: { total_return: mv(2.0352), cagr: mv(0.1175), max_drawdown: mv(-0.1721), sharpe: mv(0.92, "number"), trade_count: mv(16, "trades"), win_rate: mv(0.625), profit_factor: mv(9.67, "number"), exposure: mv(0.6936), total_costs: mv(2860.02, "currency") },
    benchmark: { total_return: mv(2.9195), cagr: mv(0.1465), max_drawdown: mv(-0.2561), sharpe: mv(0.96, "number") },
  },
};

const EQUITY = [
  { ts: "2016-01-04T14:30:00+00:00", equity: 100000, position: 0, drawdown: 0, benchmark: 99900, benchmark_drawdown: 0 },
  { ts: "2016-01-05T14:30:00+00:00", equity: 101000, position: 10, drawdown: 0, benchmark: 99000, benchmark_drawdown: -0.009 },
  { ts: "2016-01-06T14:30:00+00:00", equity: 99000, position: 10, drawdown: -0.0198, benchmark: 100500, benchmark_drawdown: 0 },
];
const TRADE = { trade_no: 1, entry_time: "2016-01-05T14:30:00+00:00", entry_price: 100.045, exit_time: "2016-03-01T14:30:00+00:00", exit_price: 104.95, quantity: 999, gross_pnl: 5000, commission: 20.5, spread_cost: 50.2, slippage_cost: 40.1, net_pnl: 4889.2, return_pct: 0.0489, bars_held: 40, exit_reason: "signal" };

type Handler = unknown | ((url: URL, init?: RequestInit) => unknown);

function mockApi(overrides: Record<string, Handler> = {}) {
  const routes: Record<string, Handler> = {
    "GET /api/v1/settings": { llm_provider: "none", max_upload_bytes: 5242880, max_upload_rows: 200000, risk_notice: "x", trading: "none" },
    "GET /api/v1/strategies": [
      { key: "sma_cross", params: { fast: 20, slow: 100 }, description: "Enter when SMA(fast) crosses above SMA(slow)." },
      { key: "rsi_reversion", params: { period: 14, entry: 30, exit: 55 }, description: "RSI mean reversion." },
    ],
    "GET /api/v1/indicators": [{ key: "sma", name: "Simple moving average", formula: "SMA_t = mean(close)", params: { period: 20 } }],
    "GET /api/v1/data/sources": [SOURCE],
    "GET /api/v1/data/quality": QUALITY,
    "GET /api/v1/data/bars": { symbol: "SYNTH-DIRTY", timeframe: "1d", source_id: 2, points: [{ ts: "2024-01-01T14:30:00+00:00", close: 100, volume: 5 }, { ts: "2024-01-02T14:30:00+00:00", close: 101, volume: 6 }] },
    "GET /api/v1/backtests": [{ run_id: 7, symbol: "SYNTH-A", timeframe: "1d", strategy: "sma_cross", params: { fast: 20, slow: 100 }, period_start: RUN.period_start, period_end: RUN.period_end, created_at: RUN.created_at, total_return: 2.0352, max_drawdown: -0.1721, warning_count: 1 }],
    "GET /api/v1/backtests/7": RUN,
    "GET /api/v1/equity-curve/7": EQUITY,
    "GET /api/v1/trades/7": [TRADE],
    "GET /api/v1/research/7": new Response(JSON.stringify({ detail: "no research checks saved for run 7" }), { status: 404 }),
    ...overrides,
  };
  const calls: { method: string; url: URL; body: unknown }[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const method = init?.method ?? "GET";
    let body: unknown = init?.body;
    if (typeof body === "string") body = JSON.parse(body);
    calls.push({ method, url, body });
    const route = routes[`${method} ${url.pathname}`];
    if (route === undefined) return new Response(JSON.stringify({ detail: "not mocked" }), { status: 404 });
    if (route instanceof Response) return route.clone();
    const value = typeof route === "function" ? (route as (u: URL, i?: RequestInit) => unknown)(url, init) : route;
    if (value instanceof Response) return value;
    return new Response(JSON.stringify(value), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

function Where() {
  const location = useLocation();
  return <output data-testid="location">{location.pathname}</output>;
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route
          path="*"
          element={
            <>
              <App />
              <Where />
            </>
          }
        />
      </Routes>
    </MemoryRouter>,
  );
}

describe("helpers", () => {
  it("formats metric units and parameters", () => {
    expect(fmtValue(-0.1721, "ratio")).toBe("-17.21%");
    expect(fmtValue(2860.019, "currency")).toBe("2,860.02");
    expect(fmtValue(16, "trades")).toBe("16");
    expect(fmtValue(null, "number")).toBe("n/a");
    expect(params({ slow: 100, fast: 20 })).toBe("fast=20, slow=100");
  });

  it("builds round ticks that cover the range, including negative ranges", () => {
    expect(rangeTicks(98000, 412000)).toEqual([0, 100000, 200000, 300000, 400000, 500000]);
    const dd = rangeTicks(-0.256, 0);
    expect(dd[0]).toBeLessThanOrEqual(-0.256);
    expect(dd[dd.length - 1]).toBeGreaterThanOrEqual(0);
  });
});

describe("layout", () => {
  it("shows the risk notice on every page", async () => {
    mockApi();
    for (const path of ["/", "/data", "/runs", "/runs/7"]) {
      const { unmount } = renderAt(path);
      expect(screen.getByRole("note", { name: "Risk notice" })).toHaveTextContent("Not financial advice");
      expect(screen.getByRole("note", { name: "Risk notice" })).toHaveTextContent("no broker, no orders");
      unmount();
    }
  });
});

describe("data & quality", () => {
  it("loads the sample and shows rejected rows, warnings and gaps that were not filled", async () => {
    const calls = mockApi({
      "POST /api/v1/data/import-sample": { ...QUALITY.summary, source_id: 2, quality_run_id: 2, already_loaded: false },
    });
    renderAt("/data");
    expect(await screen.findByRole("heading", { name: /Quality report: SYNTH-DIRTY/ })).toBeInTheDocument();
    expect(screen.getByText("Missing bars (not filled)").nextSibling).toHaveTextContent("11");
    expect(screen.getByText("impossible_ohlc").closest("tr")).toHaveTextContent("Rejected");
    expect(screen.getByText("zero_volume").closest("tr")).toHaveTextContent("Warning");
    expect(screen.getByText("2024-02-23 14:30 UTC").closest("tr")).toHaveTextContent("3");
    await userEvent.click(screen.getByRole("button", { name: "Load sample with known defects" }));
    expect(await screen.findByText(/Loaded 251 bars from 261 rows: 10 rejected, 2 warnings, 9 gaps/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ which: "dirty" });
  });

  it("shows the empty state before any import", async () => {
    mockApi({ "GET /api/v1/data/sources": [] });
    renderAt("/data");
    expect(await screen.findByText("No data yet")).toBeInTheDocument();
  });

  it("shows the API's reason when an upload is rejected", async () => {
    mockApi({ "POST /api/v1/data/import": new Response(JSON.stringify({ detail: "missing columns: volume" }), { status: 422 }) });
    renderAt("/data");
    await screen.findByRole("heading", { name: /Quality report/ });
    const form = screen.getByRole("form", { name: "Upload a CSV" });
    fireEvent.submit(form);
    expect(await screen.findByText("missing columns: volume")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("The file was not imported");
  });

  it("hides the upload form on a read-only demo but keeps the samples", async () => {
    mockApi({
      "GET /api/v1/settings": { llm_provider: "none", max_upload_bytes: 5242880, max_upload_rows: 200000, uploads_enabled: false, risk_notice: "x", trading: "none" },
    });
    renderAt("/data");
    expect(await screen.findByText(/CSV uploads are turned off on this public demo/)).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Upload a CSV" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Load synthetic sample" })).toBeEnabled();
  });
});

describe("backtest form", () => {
  it("sends every assumption explicitly and opens the new run", async () => {
    const calls = mockApi({ "POST /api/v1/backtests": { run_id: 7 } });
    renderAt("/backtest");
    await screen.findByRole("form", { name: "Backtest settings" });
    expect(screen.getByText(/Signal at the close of bar t → fill at the open of bar t\+1/)).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Sizing"), "risk_per_trade");
    await userEvent.type(screen.getByLabelText("Stop loss (% below entry)"), "8");
    await userEvent.clear(screen.getByLabelText("fast"));
    await userEvent.type(screen.getByLabelText("fast"), "30");
    await userEvent.click(screen.getByRole("button", { name: "Run backtest" }));
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/runs/7"));
    const body = calls.find((c) => c.method === "POST")!.body as Record<string, unknown>;
    expect(body).toMatchObject({ symbol: "SYNTH-DIRTY", timeframe: "1d", strategy: "sma_cross", params: { fast: 30, slow: 100 } });
    expect(body.assumptions).toMatchObject({ commission_bps: 1, spread_bps: 5, slippage_bps: 2, sizing: "risk_per_trade", fraction: 1, risk_per_trade: 0.01, stop_loss_pct: 0.08, take_profit_pct: null, max_leverage: 1 });
  });
});

describe("run detail", () => {
  it("shows warnings, results against buy and hold, assumptions and trades", async () => {
    mockApi();
    renderAt("/runs/7");
    expect(await screen.findByRole("heading", { name: "Run 7: sma_cross on SYNTH-A 1d" })).toBeInTheDocument();
    expect(screen.getByText(/Only 16 trades/)).toBeInTheDocument();
    const maxDd = screen.getAllByText("Max drawdown")[0].closest("li")!;
    expect(maxDd).toHaveTextContent("-17.21%");
    expect(maxDd).toHaveTextContent("Buy and hold: -25.61%");
    expect(screen.getByText("Order timing").nextSibling).toHaveTextContent("signal at close of bar t, fill at open of bar t+1");
    expect(screen.getByText("Mode").nextSibling).toHaveTextContent("research only");
    const trades = await screen.findByRole("heading", { name: "Trades" });
    // The heading renders before the trades request resolves; wait for the table itself.
    await waitFor(() => expect(trades.parentElement).toHaveTextContent("4,889.20"));
    expect(await screen.findByRole("img", { name: "Equity of the strategy and of buy and hold over time" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run checks" })).toBeInTheDocument();
  });

  it("answers questions from saved results with citations, and refuses advice", async () => {
    mockApi({
      "POST /api/v1/assistant/ask": (_: URL, init?: RequestInit) => {
        const q = JSON.parse(String(init?.body)).question as string;
        return q.startsWith("Should")
          ? { answer: "I can't give trading or investment advice.", citations: [], refused: true, source: "deterministic", note: null }
          : { answer: "Max drawdown for run 7: -17.21%.", citations: [{ ref: "run-7-metrics", table: "research.metrics", keys: ["strategy.max_drawdown"], period: "2016-01-04 to 2025-12-31 UTC" }], refused: false, source: "deterministic", note: null };
      },
    });
    renderAt("/runs/7");
    await screen.findByRole("heading", { name: "Ask about this run" });
    expect(screen.getByRole("checkbox")).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "What was the max drawdown?" }));
    const sources = await screen.findByRole("list", { name: "Sources" });
    expect(within(sources).getByText(/run-7-metrics/)).toHaveTextContent("strategy.max_drawdown");
    await userEvent.click(screen.getByRole("button", { name: "Should I buy it?" }));
    expect(await screen.findByText("Not available")).toBeInTheDocument();
  });

  it("runs robustness checks with the parameter grid and shows the split", async () => {
    let posted: unknown = null;
    const research = {
      research_id: 3,
      split: { periods: { train: ["2016-01-04", "2021-12-30"], validation: ["2021-12-31", "2024-01-01"], test: ["2024-01-02", "2025-12-31"] }, selection_rule: "highest Sharpe ratio on the training period", trials: 16, selected_params: { fast: 30, slow: 150 }, selected: { train: { total_return: 1.36, sharpe: 1.17, max_drawdown: -0.12, trade_count: 3, win_rate: 1, profit_factor: null }, validation: { total_return: 0.03, sharpe: 0.19, max_drawdown: -0.08, trade_count: 1, win_rate: 1, profit_factor: null }, test: { total_return: 0.6, sharpe: 1.7, max_drawdown: -0.08, trade_count: 1, win_rate: 1, profit_factor: null } }, train_validation_rank_correlation: 0.12, caveat: "Best of 16 tries." },
      trials_table: [],
      walk_forward: { train_bars: 756, test_bars: 252, trials_per_fold: 16, folds: [{ train_period: ["2016-01-04", "2018-12-31"], test_period: ["2019-01-01", "2019-12-31"], params: { fast: 10, slow: 100 }, train_sharpe: 1, test: { total_return: 0.05, sharpe: 0.4, max_drawdown: -0.05, trade_count: 2, win_rate: 0.5, profit_factor: 1.2 } }], out_of_sample_compounded_return: 0.05, positive_folds: 1 },
      cost_sensitivity: [{ cost_multiplier: 2, total_return: 1.9, sharpe: 0.9, total_costs: 5600 }],
      parameter_sensitivity: [],
      bootstrap: { samples: 2000, seed: 11, trades: 16, mean_trade_return: { p5: 0.02, p50: 0.08, p95: 0.15 }, compounded_return: { p5: 0.5, p50: 2, p95: 5 }, probability_mean_below_zero: 0.007, note: "Assumes independence." },
    };
    let saved = false;
    mockApi({
      "POST /api/v1/research/7": (_: URL, init?: RequestInit) => {
        posted = JSON.parse(String(init?.body));
        saved = true;
        return research;
      },
      "GET /api/v1/research/7": () => (saved ? research : new Response(JSON.stringify({ detail: "none" }), { status: 404 })),
    });
    renderAt("/runs/7");
    const fast = await screen.findByLabelText("fast values to try");
    expect(fast).toHaveValue("10, 15, 20, 30");
    await userEvent.click(screen.getByRole("button", { name: "Run checks" }));
    expect(await screen.findByText(/Chronological split \(research run 3\)/)).toBeInTheDocument();
    expect(posted).toEqual({ space: { fast: [10, 15, 20, 30], slow: [50, 75, 100, 150] } });
    expect(screen.getByText("validation").closest("tr")).toHaveTextContent("3.00%");
    expect(screen.getByText(/probability the mean is below zero 0.7%/)).toBeInTheDocument();
  });

  it("generates a report and offers both downloads", async () => {
    mockApi({ "POST /api/v1/reports/7": { markdown: { report_id: 11, sha256: "a".repeat(64) }, html: { report_id: 12, sha256: "b".repeat(64) } } });
    renderAt("/runs/7");
    await userEvent.click(await screen.findByRole("button", { name: "Generate report" }));
    expect(await screen.findByRole("link", { name: "Download Markdown" })).toHaveAttribute("href", "/api/v1/reports/11/download");
    expect(screen.getByRole("link", { name: "Download HTML" })).toHaveAttribute("href", "/api/v1/reports/12/download");
  });

  it("shows a clear error for a missing run", async () => {
    mockApi({ "GET /api/v1/backtests/99": new Response(JSON.stringify({ detail: "run 99 not found" }), { status: 404 }) });
    renderAt("/runs/99");
    expect(await screen.findByText("run 99 not found")).toBeInTheDocument();
  });
});

describe("series chart", () => {
  it("labels both series and reads values from the keyboard", () => {
    render(
      <SeriesChart
        dates={["2024-01-01", "2024-01-02"]}
        series={[
          { key: "a", label: "Strategy", slot: 1, values: [100, 110] },
          { key: "b", label: "Buy and hold", slot: 2, dashed: true, values: [100, 90] },
        ]}
        format={(v) => v.toFixed(0)}
        ariaLabel="Equity"
      />,
    );
    const chart = screen.getByRole("img", { name: "Equity" });
    expect(chart).toHaveTextContent("Strategy 110");
    expect(chart).toHaveTextContent("Buy and hold 90");
    fireEvent.keyDown(chart, { key: "ArrowRight" });
    const tip = screen.getByRole("status");
    expect(tip).toHaveTextContent("2024-01-01 UTC");
    expect(tip).toHaveTextContent("Strategy: 100");
    expect(tip).toHaveTextContent("Buy and hold: 100");
  });
});
