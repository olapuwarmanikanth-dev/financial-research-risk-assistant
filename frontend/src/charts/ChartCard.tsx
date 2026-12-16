import { useState, type ReactNode } from "react";

interface Props {
  title: string;
  subtitle?: ReactNode;
  controls?: ReactNode;
  table: ReactNode;
  children: ReactNode;
}

/** A chart with a title, optional controls and a "Table" toggle - every chart has a table view. */
export function ChartCard({ title, subtitle, controls, table, children }: Props) {
  const [asTable, setAsTable] = useState(false);
  return (
    <section className="card chart-card" aria-label={title}>
      <header className="card-head">
        <div>
          <h2>{title}</h2>
          {subtitle && <p className="muted small">{subtitle}</p>}
        </div>
        <div className="card-controls">
          {controls}
          <button type="button" className="btn btn-ghost" aria-pressed={asTable} onClick={() => setAsTable((v) => !v)}>
            {asTable ? "Chart" : "Table"}
          </button>
        </div>
      </header>
      {asTable ? <div className="table-wrap">{table}</div> : children}
    </section>
  );
}
