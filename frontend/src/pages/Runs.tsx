import { Link } from "react-router-dom";
import { get } from "../api/client";
import type { RunRow } from "../api/types";
import { Empty, ErrorState, Loading, StatusPill } from "../components/States";
import { useAsync } from "../hooks/useAsync";
import { day, params, pct } from "../format";

export function Runs() {
  const runs = useAsync(() => get<RunRow[]>("/api/v1/backtests"), []);
  return (
    <>
      <h1>Runs</h1>
      {runs.loading && <Loading />}
      {runs.error && <ErrorState message={runs.error} onRetry={runs.reload} />}
      {runs.data && runs.data.length === 0 && (
        <Empty title="No runs yet">
          <Link to="/backtest">Run a backtest</Link> to see it here.
        </Empty>
      )}
      {runs.data && runs.data.length > 0 && (
        <section className="card table-wrap">
          <table>
            <thead>
              <tr>
                <th>Run</th>
                <th>Data</th>
                <th>Strategy</th>
                <th>Period (UTC)</th>
                <th className="num">Total return</th>
                <th className="num">Max drawdown</th>
                <th>Warnings</th>
              </tr>
            </thead>
            <tbody>
              {runs.data.map((r) => (
                <tr key={r.run_id}>
                  <td>
                    <Link to={`/runs/${r.run_id}`}>Run {r.run_id}</Link>
                  </td>
                  <td>
                    {r.symbol} {r.timeframe}
                  </td>
                  <td>
                    {r.strategy} <span className="muted small">{params(r.params)}</span>
                  </td>
                  <td className="small">
                    {day(r.period_start)} – {day(r.period_end)}
                  </td>
                  <td className="num">{pct(r.total_return, 2)}</td>
                  <td className="num">{pct(r.max_drawdown, 2)}</td>
                  <td>{r.warning_count > 0 ? <StatusPill kind="serious">{r.warning_count}</StatusPill> : <span className="muted">none</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </>
  );
}
