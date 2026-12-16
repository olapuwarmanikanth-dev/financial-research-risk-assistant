import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, downloadUrl, get, post } from "../api/client";
import type { Answer, EquityPoint, ReportIds, Research, Run, Settings, Strategy, Trade } from "../api/types";
import { ChartCard } from "../charts/ChartCard";
import { SeriesChart } from "../charts/SeriesChart";
import { ErrorState, Loading, StatusPill } from "../components/States";
import { useAsync } from "../hooks/useAsync";
import { day, fmtMetric, fmtValue, METRIC_LABELS, money, params, pct, utc } from "../format";

const HEADLINE = ["total_return", "cagr", "max_drawdown", "sharpe", "trade_count", "win_rate", "profit_factor", "exposure"];

export function RunDetail() {
  const runId = Number(useParams().runId);
  const run = useAsync(() => get<Run>(`/api/v1/backtests/${runId}`), [runId]);
  if (run.loading && !run.data) return <Loading label="Loading run…" />;
  if (run.error) return <ErrorState message={run.error} onRetry={run.reload} />;
  if (!run.data) return null;
  const r = run.data;
  const a = r.assumptions;
  return (
    <>
      <p className="small">
        <Link to="/runs">← All runs</Link>
      </p>
      <h1>
        Run {r.run_id}: {r.strategy} on {r.symbol} {r.timeframe}
      </h1>
      <p className="muted">
        {day(r.period_start)} to {day(r.period_end)} (UTC) · parameters {params(r.params)} · data {r.file_name} (
        {r.is_synthetic ? "synthetic" : "imported"})
      </p>

      {r.warnings.length > 0 && (
        <section className="card" aria-labelledby="warn">
          <h2 id="warn">Warnings</h2>
          <ul className="warnings">
            {r.warnings.map((w) => (
              <li key={w}>
                <StatusPill kind="serious">Warning</StatusPill> {w}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="card" aria-labelledby="headline">
        <h2 id="headline">Results (hypothetical, after the costs below)</h2>
        <ul className="tiles">
          {HEADLINE.map((k) => (
            <li key={k} className="tile">
              <span className="tile-label">{METRIC_LABELS[k]}</span>
              <span className="tile-value">{fmtMetric(r.metrics.strategy[k])}</span>
              {r.metrics.benchmark[k] && <span className="delta">Buy and hold: {fmtMetric(r.metrics.benchmark[k])}</span>}
            </li>
          ))}
        </ul>
      </section>

      <Curves runId={runId} />

      <div className="grid-2">
        <section className="card" aria-labelledby="assumptions">
          <h2 id="assumptions">Assumptions (stored with the run)</h2>
          <dl className="kv">
            {[
              ["Initial capital", money(a.initial_capital)],
              ["Commission", `${a.commission_bps} bps per fill`],
              ["Spread", `${a.spread_bps} bps (half per fill)`],
              ["Slippage", `${a.slippage_bps} bps per fill, adverse`],
              ["Sizing", a.sizing === "fixed_fraction" ? `${pct(a.fraction, 0)} of equity per entry` : `${pct(a.risk_per_trade, 1)} of equity at risk per trade`],
              ["Stop loss", a.stop_loss_pct ? pct(a.stop_loss_pct) : "none"],
              ["Take profit", a.take_profit_pct ? pct(a.take_profit_pct) : "none"],
              ["Order timing", a.execution],
              ["Same-bar stop/target", a.same_bar_priority],
              ["Mode", a.mode],
            ].map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
        </section>
        <section className="card" aria-labelledby="all-metrics">
          <h2 id="all-metrics">All metrics</h2>
          <div className="table-wrap">
            <table className="compare">
              <thead>
                <tr>
                  <th>Metric</th>
                  <th className="num">Strategy</th>
                  <th className="num">Buy and hold</th>
                </tr>
              </thead>
              <tbody>
                {Object.keys(METRIC_LABELS)
                  .filter((k) => k in r.metrics.strategy)
                  .map((k) => (
                    <tr key={k}>
                      <td>{METRIC_LABELS[k]}</td>
                      <td className="num">{fmtMetric(r.metrics.strategy[k])}</td>
                      <td className="num">{r.metrics.benchmark[k] ? fmtMetric(r.metrics.benchmark[k]) : ""}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
          <p className="hint">
            Reproducibility: bars SHA-256 <span className="mono">{r.bars_sha256.slice(0, 16)}…</span>, code {r.code_version}, processing v
            {r.processing_version}.
          </p>
        </section>
      </div>

      <Trades runId={runId} />
      <ResearchPanel run={r} />
      <ReportPanel runId={runId} />
      <AssistantPanel runId={runId} />
    </>
  );
}

function Curves({ runId }: { runId: number }) {
  const eq = useAsync(() => get<EquityPoint[]>(`/api/v1/equity-curve/${runId}`), [runId]);
  if (eq.loading && !eq.data) return <Loading label="Loading equity curve…" />;
  if (eq.error) return <ErrorState message={eq.error} onRetry={eq.reload} />;
  if (!eq.data?.length) return null;
  const pts = eq.data;
  const dates = pts.map((p) => p.ts);
  const sample = pts.filter((_, i) => i % 21 === 0 || i === pts.length - 1);
  const table = (field: "equity" | "drawdown") => (
    <table>
      <thead>
        <tr>
          <th>Bar (UTC)</th>
          <th className="num">Strategy</th>
          <th className="num">Buy and hold</th>
        </tr>
      </thead>
      <tbody>
        {sample.map((p) => (
          <tr key={p.ts}>
            <td>{day(p.ts)}</td>
            <td className="num">{field === "equity" ? money(p.equity) : pct(p.drawdown)}</td>
            <td className="num">{field === "equity" ? money(p.benchmark) : pct(p.benchmark_drawdown)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
  return (
    <div className="grid-2">
      <ChartCard title="Equity" subtitle="Marked at each close. Table view: every 21st bar." table={table("equity")}>
        <SeriesChart
          dates={dates}
          series={[
            { key: "strategy", label: "Strategy", slot: 1, values: pts.map((p) => p.equity) },
            { key: "benchmark", label: "Buy and hold", slot: 2, dashed: true, values: pts.map((p) => p.benchmark) },
          ]}
          format={(v) => (Math.abs(v) >= 1000 ? `${Math.round(v / 1000)}k` : v.toFixed(0))}
          ariaLabel="Equity of the strategy and of buy and hold over time"
        />
      </ChartCard>
      <ChartCard title="Drawdown" subtitle="Fall from the running peak (0% = at a new high)." table={table("drawdown")}>
        <SeriesChart
          dates={dates}
          series={[
            { key: "strategy", label: "Strategy", slot: 1, values: pts.map((p) => p.drawdown) },
            { key: "benchmark", label: "Buy and hold", slot: 2, dashed: true, values: pts.map((p) => p.benchmark_drawdown) },
          ]}
          format={(v) => `${(v * 100).toFixed(0)}%`}
          includeZero
          ariaLabel="Drawdown of the strategy and of buy and hold over time"
        />
      </ChartCard>
    </div>
  );
}

function Trades({ runId }: { runId: number }) {
  const trades = useAsync(() => get<Trade[]>(`/api/v1/trades/${runId}`), [runId]);
  return (
    <section className="card" aria-labelledby="trades">
      <h2 id="trades">Trades</h2>
      {trades.loading && !trades.data && <Loading />}
      {trades.error && <ErrorState message={trades.error} onRetry={trades.reload} />}
      {trades.data && trades.data.length === 0 && <p className="muted">No trades in this period.</p>}
      {trades.data && trades.data.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th className="num">#</th>
                <th>Entry (UTC)</th>
                <th>Exit (UTC)</th>
                <th className="num">Qty</th>
                <th className="num">Entry fill</th>
                <th className="num">Exit fill</th>
                <th className="num">Costs</th>
                <th className="num">Net P&amp;L</th>
                <th className="num">Return</th>
                <th>Exit</th>
              </tr>
            </thead>
            <tbody>
              {trades.data.map((t) => (
                <tr key={t.trade_no}>
                  <td className="num">{t.trade_no}</td>
                  <td className="small">{utc(t.entry_time)}</td>
                  <td className="small">{utc(t.exit_time)}</td>
                  <td className="num">{t.quantity}</td>
                  <td className="num">{t.entry_price.toFixed(4)}</td>
                  <td className="num">{t.exit_price.toFixed(4)}</td>
                  <td className="num">{money(t.commission + t.spread_cost + t.slippage_cost)}</td>
                  <td className="num">{money(t.net_pnl)}</td>
                  <td className="num">{pct(t.return_pct, 2)}</td>
                  <td>{t.exit_reason.replace(/_/g, " ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function ResearchPanel({ run }: { run: Run }) {
  const research = useAsync(
    () => get<Research>(`/api/v1/research/${run.run_id}`).catch((e: unknown) => (e instanceof ApiError && e.status === 404 ? null : Promise.reject(e))),
    [run.run_id],
  );
  const strategies = useAsync(() => get<Strategy[]>("/api/v1/strategies"), []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const defaults = strategies.data?.find((s) => s.key === run.strategy)?.params ?? run.params;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const f = new FormData(event.currentTarget);
    const space = Object.fromEntries(
      Object.keys(defaults).map((k) => [
        k,
        String(f.get(`g_${k}`))
          .split(",")
          .map((x) => Number(x.trim()))
          .filter((x) => Number.isFinite(x)),
      ]),
    );
    setBusy(true);
    setError(null);
    try {
      await post(`/api/v1/research/${run.run_id}`, { space });
      research.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const suggestion = (v: number) => [0.5, 0.75, 1, 1.5].map((m) => Math.max(1, Math.round(v * m))).filter((x, i, arr) => arr.indexOf(x) === i).join(", ");
  const res = research.data;
  return (
    <section className="card" aria-labelledby="research">
      <h2 id="research">Robustness checks</h2>
      <p className="muted small">
        Parameters are chosen on the training period only; validation shows how that choice held up; the test period is scored once.
        Every combination tried counts against the result (multiple-testing risk).
      </p>
      <form onSubmit={(e) => void submit(e)} aria-label="Research settings">
        <div className="form-grid">
          {Object.entries(defaults).map(([k, v]) => (
            <label key={k} className="field">
              {k} values to try
              <input type="text" name={`g_${k}`} defaultValue={suggestion(v)} required />
            </label>
          ))}
        </div>
        <div className="actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? "Running checks…" : res ? "Run checks again" : "Run checks"}
          </button>
          <span className="hint">At most 60 combinations. 60/20/20 chronological split; walk-forward 756 training / 252 test bars.</span>
        </div>
      </form>
      {busy && <Loading label="Running split test, walk-forward, sensitivity and bootstrap…" />}
      {error && <ErrorState message={error} />}
      {research.error && <ErrorState message={research.error} onRetry={research.reload} />}
      {res && <ResearchResults r={res} />}
    </section>
  );
}

function ResearchResults({ r }: { r: Research }) {
  const s = r.split;
  return (
    <>
      <h3 className="spaced">Chronological split (research run {r.research_id})</h3>
      <p className="small">
        Selected {params(s.selected_params)} by {s.selection_rule}, out of {s.trials} combinations.
        {s.train_validation_rank_correlation !== null &&
          ` Rank correlation of training vs validation Sharpe across all tries: ${s.train_validation_rank_correlation.toFixed(2)}.`}
      </p>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Period</th>
              <th>Dates (UTC)</th>
              <th className="num">Return</th>
              <th className="num">Sharpe</th>
              <th className="num">Max drawdown</th>
              <th className="num">Trades</th>
            </tr>
          </thead>
          <tbody>
            {(["train", "validation", "test"] as const).map((k) => (
              <tr key={k}>
                <td>{k}</td>
                <td className="small">
                  {day(s.periods[k][0])} – {day(s.periods[k][1])}
                </td>
                <td className="num">{pct(s.selected[k].total_return, 2)}</td>
                <td className="num">{fmtValue(s.selected[k].sharpe, "number")}</td>
                <td className="num">{pct(s.selected[k].max_drawdown, 2)}</td>
                <td className="num">{fmtValue(s.selected[k].trade_count, "trades")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="hint">{s.caveat}</p>

      <div className="grid-2">
        <div>
          <h3>Walk-forward</h3>
          <p className="small">
            {r.walk_forward.positive_folds} of {r.walk_forward.folds.length} out-of-sample folds positive; compounded out-of-sample return{" "}
            {pct(r.walk_forward.out_of_sample_compounded_return, 2)}.
          </p>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Test period (UTC)</th>
                  <th>Chosen on prior bars</th>
                  <th className="num">Return</th>
                  <th className="num">Trades</th>
                </tr>
              </thead>
              <tbody>
                {r.walk_forward.folds.map((f) => (
                  <tr key={f.test_period[0]}>
                    <td className="small">
                      {day(f.test_period[0])} – {day(f.test_period[1])}
                    </td>
                    <td className="small">{params(f.params)}</td>
                    <td className="num">{pct(f.test.total_return, 2)}</td>
                    <td className="num">{fmtValue(f.test.trade_count, "trades")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        <div>
          <h3>Cost sensitivity</h3>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Costs</th>
                  <th className="num">Return</th>
                  <th className="num">Sharpe</th>
                  <th className="num">Costs paid</th>
                </tr>
              </thead>
              <tbody>
                {r.cost_sensitivity.map((c) => (
                  <tr key={c.cost_multiplier}>
                    <td>{c.cost_multiplier}× stated</td>
                    <td className="num">{pct(c.total_return, 2)}</td>
                    <td className="num">{fmtValue(c.sharpe, "number")}</td>
                    <td className="num">{fmtValue(c.total_costs, "currency")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <h3 className="spaced">Bootstrap of trade returns</h3>
          {r.bootstrap.samples && r.bootstrap.mean_trade_return ? (
            <p className="small">
              {r.bootstrap.samples} resamples of {r.bootstrap.trades} trades (seed {r.bootstrap.seed}): mean trade return between{" "}
              {pct(r.bootstrap.mean_trade_return.p5, 2)} and {pct(r.bootstrap.mean_trade_return.p95, 2)} (5th–95th percentile);
              probability the mean is below zero {pct(r.bootstrap.probability_mean_below_zero, 1)}. {r.bootstrap.note}
            </p>
          ) : (
            <p className="small muted">{r.bootstrap.note}</p>
          )}
        </div>
      </div>
    </>
  );
}

function ReportPanel({ runId }: { runId: number }) {
  const [ids, setIds] = useState<ReportIds | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function create() {
    setBusy(true);
    setError(null);
    try {
      setIds(await post<ReportIds>(`/api/v1/reports/${runId}`));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card" aria-labelledby="report">
      <h2 id="report">Report</h2>
      <p className="muted small">
        A deterministic report built from the saved rows: risk notice, assumptions, metrics, warnings, trades, data quality, robustness
        checks, limitations and reproducibility hashes.
      </p>
      <div className="actions">
        <button type="button" className="btn" disabled={busy} onClick={() => void create()}>
          Generate report
        </button>
        {ids && (
          <>
            <a className="btn" href={downloadUrl(ids.markdown.report_id)}>
              Download Markdown
            </a>
            <a className="btn" href={downloadUrl(ids.html.report_id)}>
              Download HTML
            </a>
            <span className="hint mono">sha256 {ids.markdown.sha256.slice(0, 12)}…</span>
          </>
        )}
      </div>
      {error && <ErrorState message={error} />}
    </section>
  );
}

const EXAMPLES = ["What was the max drawdown?", "How does it compare with buy and hold?", "What costs were assumed?", "Is it robust out of sample?", "Should I buy it?"];

function AssistantPanel({ runId }: { runId: number }) {
  const settings = useAsync(() => get<Settings>("/api/v1/settings"), []);
  const [question, setQuestion] = useState("");
  const [useLlm, setUseLlm] = useState(false);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const llmOn = settings.data?.llm_provider === "anthropic";

  async function ask(q: string) {
    if (q.trim().length < 2) return;
    setBusy(true);
    setError(null);
    try {
      setAnswer(await post<Answer>("/api/v1/assistant/ask", { run_id: runId, question: q, use_llm: useLlm && llmOn }));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" aria-labelledby="assistant">
      <h2 id="assistant">Ask about this run</h2>
      <p className="muted small">
        Answers come only from this run’s saved results, with the table and period cited. There is no news, macro data or live
        price here, and no advice.
      </p>
      <form
        className="ask"
        onSubmit={(e) => {
          e.preventDefault();
          void ask(question);
        }}
      >
        <label className="sr-only" htmlFor="question">
          Question
        </label>
        <input id="question" type="text" value={question} maxLength={500} onChange={(e) => setQuestion(e.target.value)} placeholder="e.g. What was the Sharpe ratio?" />
        <button type="submit" className="btn btn-primary" disabled={busy}>
          Ask
        </button>
        <label className="check">
          <input type="checkbox" checked={useLlm && llmOn} disabled={!llmOn} onChange={(e) => setUseLlm(e.target.checked)} />
          LLM summary {llmOn ? "(numbers checked against saved results)" : "(off: LLM_PROVIDER=none)"}
        </label>
      </form>
      <div className="actions">
        {EXAMPLES.map((q) => (
          <button key={q} type="button" className="btn btn-ghost small" onClick={() => (setQuestion(q), void ask(q))}>
            {q}
          </button>
        ))}
      </div>
      {busy && <Loading label="Looking it up…" />}
      {error && <ErrorState message={error} />}
      {answer && (
        <div className="answer" role="status" aria-live="polite">
          {answer.refused && <StatusPill kind="warning">Not available</StatusPill>} <span>{answer.answer}</span>
          {answer.citations.length > 0 && (
            <ul className="citations" aria-label="Sources">
              {answer.citations.map((c) => (
                <li key={c.ref + c.keys.join()}>
                  [{c.ref}] {c.table}
                  {c.keys.length ? `: ${c.keys.join(", ")}` : ""} · {c.period}
                </li>
              ))}
            </ul>
          )}
          <p className="hint">
            Source: {answer.source === "llm" ? "LLM summary, numbers verified" : "deterministic lookup"}
            {answer.note ? ` · ${answer.note}` : ""}
          </p>
        </div>
      )}
    </section>
  );
}
