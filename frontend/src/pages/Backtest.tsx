import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { get, post } from "../api/client";
import type { Source, Strategy } from "../api/types";
import { Empty, ErrorState, Loading } from "../components/States";
import { useAsync } from "../hooks/useAsync";

export function Backtest() {
  const navigate = useNavigate();
  const sources = useAsync(() => get<Source[]>("/api/v1/data/sources"), []);
  const strategies = useAsync(() => get<Strategy[]>("/api/v1/strategies"), []);
  const [strategyKey, setStrategyKey] = useState("sma_cross");
  const [sizing, setSizing] = useState<"fixed_fraction" | "risk_per_trade">("fixed_fraction");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (sources.loading || strategies.loading) return <Loading />;
  if (sources.error || strategies.error)
    return <ErrorState message={(sources.error ?? strategies.error)!} onRetry={() => (sources.reload(), strategies.reload())} />;
  const series = (sources.data ?? []).filter((s) => s.is_current);
  if (!series.length) return <Empty title="No data loaded">Load the synthetic sample on the Data &amp; quality page first.</Empty>;
  const strategy = strategies.data!.find((s) => s.key === strategyKey) ?? strategies.data![0];

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const f = new FormData(event.currentTarget);
    const num = (k: string) => Number(f.get(k));
    // Only one sizing field is on screen; the other keeps its default so the request stays valid.
    const numOr = (k: string, fallback: number) => (f.get(k) === null || f.get(k) === "" ? fallback : Number(f.get(k)));
    const opt = (k: string) => (f.get(k) ? Number(f.get(k)) / 100 : null);
    const [symbol, timeframe] = String(f.get("series")).split("|");
    const body = {
      symbol,
      timeframe,
      strategy: strategy.key,
      params: Object.fromEntries(Object.keys(strategy.params).map((k) => [k, num(`p_${k}`)])),
      start: f.get("start") || null,
      end: f.get("end") || null,
      assumptions: {
        initial_capital: num("initial_capital"),
        commission_bps: num("commission_bps"),
        spread_bps: num("spread_bps"),
        slippage_bps: num("slippage_bps"),
        sizing,
        fraction: numOr("fraction", 100) / 100,
        risk_per_trade: numOr("risk_per_trade", 1) / 100,
        max_leverage: 1,
        stop_loss_pct: opt("stop_loss_pct"),
        take_profit_pct: opt("take_profit_pct"),
      },
    };
    setBusy(true);
    setError(null);
    try {
      const r = await post<{ run_id: number }>("/api/v1/backtests", body);
      navigate(`/runs/${r.run_id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  return (
    <>
      <h1>New backtest</h1>
      <form className="card" onSubmit={(e) => void submit(e)} aria-label="Backtest settings">
        <fieldset className="group">
          <legend>Hypothesis</legend>
          <div className="form-grid">
            <label className="field">
              Data
              <select name="series" defaultValue={`${series[0].symbol}|${series[0].timeframe}`}>
                {series.map((s) => (
                  <option key={s.source_id} value={`${s.symbol}|${s.timeframe}`}>
                    {s.symbol} {s.timeframe} ({s.bars_loaded} bars)
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              Strategy
              <select value={strategy.key} onChange={(e) => setStrategyKey(e.target.value)}>
                {strategies.data!.map((s) => (
                  <option key={s.key} value={s.key}>
                    {s.key}
                  </option>
                ))}
              </select>
            </label>
            {Object.entries(strategy.params).map(([k, v]) => (
              <label key={`${strategy.key}-${k}`} className="field">
                {k}
                <input type="number" name={`p_${k}`} defaultValue={v} step="any" required />
              </label>
            ))}
            <label className="field">
              From (UTC, optional)
              <input type="date" name="start" />
            </label>
            <label className="field">
              To (UTC, optional)
              <input type="date" name="end" />
            </label>
          </div>
          <p className="hint">{strategy.description} Bars before “From” are used only to warm up indicators.</p>
        </fieldset>
        <fieldset className="group">
          <legend>Costs (charged on every fill)</legend>
          <div className="form-grid">
            <label className="field">
              Initial capital
              <input type="number" name="initial_capital" defaultValue={100000} min={1} step="any" required />
            </label>
            <label className="field">
              Commission (bps of notional)
              <input type="number" name="commission_bps" defaultValue={1} min={0} max={100} step="any" required />
            </label>
            <label className="field">
              Bid-ask spread (bps, half paid per fill)
              <input type="number" name="spread_bps" defaultValue={5} min={0} max={500} step="any" required />
            </label>
            <label className="field">
              Slippage (bps per fill, adverse)
              <input type="number" name="slippage_bps" defaultValue={2} min={0} max={500} step="any" required />
            </label>
          </div>
        </fieldset>
        <fieldset className="group">
          <legend>Position sizing and exits</legend>
          <div className="form-grid">
            <label className="field">
              Sizing
              <select value={sizing} onChange={(e) => setSizing(e.target.value as typeof sizing)}>
                <option value="fixed_fraction">Fixed fraction of equity</option>
                <option value="risk_per_trade">Risk per trade (needs a stop)</option>
              </select>
            </label>
            {sizing === "fixed_fraction" ? (
              <label className="field">
                Equity committed per entry (%)
                <input key="fraction" type="number" name="fraction" defaultValue={100} min={1} max={100} step="any" required />
              </label>
            ) : (
              <label className="field">
                Equity lost if stopped (%)
                <input key="risk_per_trade" type="number" name="risk_per_trade" defaultValue={1} min={0.1} max={10} step="any" required />
              </label>
            )}
            <label className="field">
              Stop loss (% below entry)
              <input type="number" name="stop_loss_pct" min={0.1} max={99} step="any" required={sizing === "risk_per_trade"} placeholder="none" />
            </label>
            <label className="field">
              Take profit (% above entry)
              <input type="number" name="take_profit_pct" min={0.1} max={999} step="any" placeholder="none" />
            </label>
          </div>
          <ul className="hint">
            <li>Long only, whole units, no leverage. Orders are simulated; nothing is sent anywhere.</li>
            <li>Signal at the close of bar t → fill at the open of bar t+1. Stops and targets are checked against each bar’s low/high; if both are reachable in the same bar, the stop is assumed first. A gap past a level fills at the open.</li>
          </ul>
        </fieldset>
        <div className="actions">
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? "Running…" : "Run backtest"}
          </button>
        </div>
        {error && <ErrorState title="The backtest was not run" message={error} />}
      </form>
    </>
  );
}
