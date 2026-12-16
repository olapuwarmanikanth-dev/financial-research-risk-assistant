import { Link } from "react-router-dom";
import { get } from "../api/client";
import type { Indicator, Strategy } from "../api/types";
import { ErrorState, Loading } from "../components/States";
import { useAsync } from "../hooks/useAsync";

export function Home() {
  const strategies = useAsync(() => get<Strategy[]>("/api/v1/strategies"), []);
  const indicators = useAsync(() => get<Indicator[]>("/api/v1/indicators"), []);
  return (
    <>
      <h1>Research and risk lab</h1>
      <p>
        Test a trading <em>hypothesis</em> on historical bars and see how it would have behaved: every cost, timing rule and
        sizing assumption is stated and stored with the result, so any figure can be traced back and reproduced.
      </p>
      <ol>
        <li>
          <Link to="/data">Load data</Link>: the offline synthetic sample, or your own OHLCV CSV. Validation and a gap audit
          run on import; nothing is filled in silently.
        </li>
        <li>
          <Link to="/backtest">Run a backtest</Link> with explicit commission, spread, slippage, sizing and stop/target
          rules. Signals use bars up to the close of bar t and fill at the open of bar t+1.
        </li>
        <li>
          Open the run to check robustness (chronological train/validation/test split, walk-forward, cost sensitivity,
          bootstrap), export a report, and ask questions answered only from the saved results.
        </li>
      </ol>
      <div className="grid-2">
        <section className="card" aria-labelledby="strategies">
          <h2 id="strategies">Strategy hypotheses</h2>
          {strategies.loading && <Loading />}
          {strategies.error && <ErrorState message={strategies.error} onRetry={strategies.reload} />}
          <ul>
            {strategies.data?.map((s) => (
              <li key={s.key}>
                <strong>{s.key}</strong>: {s.description}
              </li>
            ))}
          </ul>
        </section>
        <section className="card" aria-labelledby="indicators">
          <h2 id="indicators">Indicator formulas</h2>
          {indicators.loading && <Loading />}
          {indicators.error && <ErrorState message={indicators.error} onRetry={indicators.reload} />}
          <dl className="kv">
            {indicators.data?.map((i) => (
              <div key={i.key}>
                <dt>{i.name}</dt>
                <dd className="mono small">{i.formula}</dd>
              </div>
            ))}
          </dl>
        </section>
      </div>
    </>
  );
}
