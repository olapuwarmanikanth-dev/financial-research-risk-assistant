import { useState, type FormEvent } from "react";
import { get, post, postForm } from "../api/client";
import type { ImportResult, Quality, Settings, Source } from "../api/types";
import { ChartCard } from "../charts/ChartCard";
import { SeriesChart } from "../charts/SeriesChart";
import { Empty, ErrorState, Loading, StatusPill } from "../components/States";
import { useAsync } from "../hooks/useAsync";
import { day, utc } from "../format";

interface Bars {
  symbol: string;
  points: { ts: string; close: number; volume: number }[];
}

export function Data() {
  const sources = useAsync(() => get<Source[]>("/api/v1/data/sources"), []);
  const settings = useAsync(() => get<Settings>("/api/v1/settings"), []);
  const uploadsEnabled = settings.data?.uploads_enabled !== false;
  const [selected, setSelected] = useState<number | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const sourceId = selected ?? sources.data?.[0]?.source_id ?? null;
  const current = sources.data?.find((s) => s.source_id === sourceId) ?? null;

  async function run(action: () => Promise<ImportResult>) {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const r = await action();
      setMessage(
        r.already_loaded
          ? `This exact file was already loaded (source ${r.source_id}); a new quality run was recorded.`
          : `Loaded ${r.bars_loaded} bars from ${r.rows_read} rows: ${r.rejected} rejected, ${r.warnings} warnings, ${r.gaps} gaps.`,
      );
      setSelected(r.source_id);
      sources.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void run(() => postForm<ImportResult>("/api/v1/data/import", form));
  }

  return (
    <>
      <h1>Data &amp; quality</h1>
      <section className="card" aria-labelledby="load">
        <h2 id="load">Load bars</h2>
        <p className="muted small">
          Bars are validated on import: timestamps, order, duplicates, impossible OHLC values, non-finite numbers and volume.
          Rejected bars are left out and every missing interval is reported. Nothing is interpolated or filled.
        </p>
        <div className="actions">
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void run(() => post("/api/v1/data/import-sample", { which: "clean" }))}>
            Load synthetic sample
          </button>
          <button type="button" className="btn" disabled={busy} onClick={() => void run(() => post("/api/v1/data/import-sample", { which: "dirty" }))}>
            Load sample with known defects
          </button>
        </div>
        {uploadsEnabled ? (
          <form onSubmit={upload} aria-label="Upload a CSV">
            <fieldset className="group">
              <legend>Or upload a CSV (timestamp, open, high, low, close, volume)</legend>
              <div className="form-grid">
                <label className="field">
                  File (.csv)
                  <input type="file" name="file" accept=".csv,text/csv" required />
                </label>
                <label className="field">
                  Symbol
                  <input type="text" name="symbol" required pattern="[A-Za-z0-9][A-Za-z0-9._\-]{0,19}" placeholder="MYDATA" />
                </label>
                <label className="field">
                  Timeframe
                  <select name="timeframe" defaultValue="1d">
                    <option value="1d">1 day (weekday calendar)</option>
                    <option value="1h">1 hour (24x7 calendar)</option>
                  </select>
                </label>
                <label className="field">
                  Time zone of naive timestamps
                  <input type="text" name="source_timezone" required defaultValue="America/New_York" />
                </label>
                <label className="field">
                  Data licence / source note
                  <input type="text" name="license_note" maxLength={300} placeholder="Where the data came from and its terms" />
                </label>
              </div>
              <div className="actions">
                <button type="submit" className="btn" disabled={busy}>
                  Validate and import
                </button>
                <span className="hint">Bar times are the bar open. Stored in UTC; the source zone and conversion are kept.</span>
              </div>
            </fieldset>
          </form>
        ) : (
          <p className="muted small" role="note">
            CSV uploads are turned off on this public demo. The synthetic samples above still load; run the project locally to import your own data.
          </p>
        )}
        {busy && <Loading label="Validating…" />}
        {message && (
          <p role="status" className="notice-inline">
            {message}
          </p>
        )}
        {error && <ErrorState title="The file was not imported" message={error} />}
      </section>

      <section className="card" aria-labelledby="sources">
        <h2 id="sources">Imports</h2>
        {sources.loading && !sources.data && <Loading />}
        {sources.error && <ErrorState message={sources.error} onRetry={sources.reload} />}
        {sources.data && sources.data.length === 0 && <Empty title="No data yet">Load the synthetic sample to start.</Empty>}
        {sources.data && sources.data.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Source</th>
                  <th>Symbol</th>
                  <th>File</th>
                  <th>Zone</th>
                  <th className="num">Rows</th>
                  <th className="num">Bars</th>
                  <th>Range (UTC)</th>
                  <th>Status</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {sources.data.map((s) => (
                  <tr key={s.source_id} aria-selected={s.source_id === sourceId}>
                    <td>{s.source_id}</td>
                    <td>
                      {s.symbol} <span className="muted small">{s.is_synthetic ? "synthetic" : "imported"}</span>
                    </td>
                    <td className="mono small">{s.file_name}</td>
                    <td>{s.source_timezone}</td>
                    <td className="num">{s.rows_read.toLocaleString()}</td>
                    <td className="num">{s.bars_loaded.toLocaleString()}</td>
                    <td className="small">
                      {day(s.first_bar)} – {day(s.last_bar)}
                    </td>
                    <td>{s.is_current ? <StatusPill kind="good">in use</StatusPill> : <span className="muted small">replaced</span>}</td>
                    <td>
                      <button type="button" className="linkish" aria-label={`Show quality for source ${s.source_id}`} onClick={() => setSelected(s.source_id)}>
                        Quality
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {sourceId !== null && <QualityPanel sourceId={sourceId} source={current} />}
    </>
  );
}

function QualityPanel({ sourceId, source }: { sourceId: number; source: Source | null }) {
  const q = useAsync(() => get<Quality>(`/api/v1/data/quality?source_id=${sourceId}`), [sourceId]);
  const bars = useAsync(
    () => (source?.is_current ? get<Bars>(`/api/v1/data/bars?symbol=${encodeURIComponent(source.symbol)}&timeframe=${source.timeframe}`) : Promise.resolve(null)),
    [source?.symbol, source?.timeframe, source?.is_current],
  );
  if (q.loading && !q.data) return <Loading label="Loading quality report…" />;
  if (q.error) return <ErrorState message={q.error} onRetry={q.reload} />;
  if (!q.data) return null;
  const s = q.data.summary;
  const rejected = q.data.issues.filter((i) => i.severity === "rejected");
  return (
    <>
      <section className="card" aria-labelledby="quality">
        <h2 id="quality">
          Quality report: {q.data.symbol} ({q.data.file_name})
        </h2>
        <p className="muted small">
          Quality run {q.data.quality_run_id}, processing version {q.data.processing_version}. {s.timezone_conversion}. Gap audit
          calendar: {s.calendar} (no exchange holidays applied, so holidays appear as gaps).
        </p>
        <ul className="tiles">
          {[
            ["Rows read", s.rows_read],
            ["Bars loaded", s.bars_loaded],
            ["Rows rejected", s.rejected],
            ["Warnings (kept)", s.warnings],
            ["Gaps", s.gaps],
            ["Missing bars (not filled)", s.missing_bars],
          ].map(([label, value]) => (
            <li key={label} className="tile">
              <span className="tile-label">{label}</span>
              <span className="tile-value">{Number(value).toLocaleString()}</span>
            </li>
          ))}
        </ul>
        <div className="grid-2">
          <div>
            <h3>Issues ({q.data.issues.length})</h3>
            {q.data.issues.length === 0 ? (
              <p className="muted">No issues found.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Result</th>
                      <th>Rule</th>
                      <th className="num">Row</th>
                      <th>Timestamp (as received)</th>
                      <th>Detail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {q.data.issues.map((i, k) => (
                      <tr key={k}>
                        <td>{i.severity === "rejected" ? <StatusPill kind="critical">Rejected</StatusPill> : <StatusPill kind="warning">Warning</StatusPill>}</td>
                        <td className="mono small">{i.rule}</td>
                        <td className="num">{i.row ?? "file"}</td>
                        <td className="mono small">{i.timestamp ?? "–"}</td>
                        <td className="small">{i.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
          <div>
            <h3>Gap audit ({q.data.gaps.length})</h3>
            {q.data.gaps.length === 0 ? (
              <p className="muted">No missing intervals.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Last bar before</th>
                      <th>First bar after</th>
                      <th className="num">Missing bars</th>
                    </tr>
                  </thead>
                  <tbody>
                    {q.data.gaps.map((g) => (
                      <tr key={g.after}>
                        <td className="small">{utc(g.after)}</td>
                        <td className="small">{utc(g.before)}</td>
                        <td className="num">{g.missing_bars}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {rejected.length > 0 && <p className="hint">Each rejected bar also leaves a one-bar gap: it is reported, never filled.</p>}
          </div>
        </div>
      </section>
      {bars.data && bars.data.points.length > 1 && (
        <ChartCard
          title={`${bars.data.symbol} close`}
          subtitle="Daily close, bars in use for backtests. Hover or use arrow keys (Shift for bigger steps)."
          table={
            <table>
              <thead>
                <tr>
                  <th>Bar open (UTC)</th>
                  <th className="num">Close</th>
                  <th className="num">Volume</th>
                </tr>
              </thead>
              <tbody>
                {bars.data.points.slice(-60).map((p) => (
                  <tr key={p.ts}>
                    <td>{utc(p.ts)}</td>
                    <td className="num">{p.close.toFixed(4)}</td>
                    <td className="num">{p.volume.toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          }
        >
          <SeriesChart
            dates={bars.data.points.map((p) => p.ts)}
            series={[{ key: "close", label: "Close", slot: 1, values: bars.data.points.map((p) => p.close) }]}
            format={(v) => v.toFixed(0)}
            ariaLabel={`${bars.data.symbol} closing price over time`}
          />
          <p className="hint">The table view lists the last 60 bars.</p>
        </ChartCard>
      )}
    </>
  );
}
