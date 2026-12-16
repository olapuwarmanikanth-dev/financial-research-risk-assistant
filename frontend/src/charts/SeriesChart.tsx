import { useState, type KeyboardEvent, type PointerEvent } from "react";
import { rangeTicks, useWidth } from "./useWidth";

export interface Series {
  key: string;
  label: string;
  values: (number | null)[];
  slot: 1 | 2; // categorical palette slot, fixed per entity (strategy = 1, benchmark = 2)
  dashed?: boolean; // secondary encoding, so identity never rests on colour alone
}

interface Props {
  dates: string[]; // ISO timestamps, one per value
  series: Series[];
  format: (v: number) => string;
  ariaLabel: string;
  height?: number;
  includeZero?: boolean;
}

const M = { top: 16, right: 150, bottom: 28, left: 64 };

/**
 * Multi-series line (<= 2 series here): 2px strokes, legend plus direct end labels, recessive grid,
 * crosshair + tooltip with every series on hover or arrow keys. The y axis need not start at 0
 * (line charts encode position, not length).
 */
export function SeriesChart({ dates, series, format, ariaLabel, height = 260, includeZero = false }: Props) {
  const { ref, width } = useWidth<HTMLDivElement>();
  const [active, setActive] = useState<number | null>(null);
  const n = dates.length;
  const plotW = Math.max(width - M.left - M.right, 40);
  const plotH = height - M.top - M.bottom;
  const all = series.flatMap((s) => s.values.filter((v): v is number => v !== null));
  const ticks = rangeTicks(Math.min(...all, ...(includeZero ? [0] : [])), Math.max(...all, ...(includeZero ? [0] : [])));
  const lo = ticks[0];
  const hi = ticks[ticks.length - 1];
  const x = (i: number) => M.left + (n <= 1 ? plotW / 2 : (i * plotW) / (n - 1));
  const y = (v: number) => M.top + plotH - ((v - lo) / (hi - lo || 1)) * plotH;

  const path = (values: (number | null)[]) => {
    let d = "";
    let pen = false;
    values.forEach((v, i) => {
      if (v === null) {
        pen = false;
        return;
      }
      d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
    });
    return d;
  };

  // Year (or month) labels at the first bar of each period that fits.
  const yearly = n > 400;
  const labels: { i: number; text: string }[] = [];
  let lastKey = "";
  let lastX = -Infinity;
  dates.forEach((d, i) => {
    const key = yearly ? d.slice(0, 4) : d.slice(0, 7);
    if (key !== lastKey && x(i) - lastX > 56) {
      labels.push({ i, text: yearly ? key : d.slice(0, 7) });
      lastX = x(i);
    }
    lastKey = key;
  });

  // End labels: keep them apart vertically.
  const ends = series
    .map((s) => {
      const idx = s.values.length - 1 - [...s.values].reverse().findIndex((v) => v !== null);
      const v = s.values[idx];
      return v === null || v === undefined ? null : { s, idx, v, y: y(v) };
    })
    .filter((e): e is NonNullable<typeof e> => e !== null)
    .sort((a, b) => a.y - b.y);
  for (let k = 1; k < ends.length; k++) if (ends[k].y - ends[k - 1].y < 30) ends[k].y = ends[k - 1].y + 30;

  function pick(event: PointerEvent<SVGRectElement>) {
    const rect = event.currentTarget.getBoundingClientRect();
    const px = ((event.clientX - rect.left) / rect.width) * plotW;
    setActive(Math.min(n - 1, Math.max(0, Math.round((px / plotW) * (n - 1)))));
  }

  function onKey(event: KeyboardEvent<SVGSVGElement>) {
    if (!n) return;
    const jump = event.shiftKey ? 20 : 1;
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      event.preventDefault();
      const step = event.key === "ArrowRight" ? jump : -jump;
      setActive((a) => Math.min(n - 1, Math.max(0, (a ?? (step > 0 ? -1 : n)) + step)));
    } else if (event.key === "Escape") setActive(null);
  }

  const tipLeft = active !== null ? Math.min(Math.max(x(active), 100), width - 100) : 0;

  return (
    <div className="chart" ref={ref}>
      {series.length > 1 && (
        <ul className="legend" aria-hidden="true">
          {series.map((s) => (
            <li key={s.key}>
              <svg width="22" height="10">
                <line x1="1" x2="21" y1="5" y2="5" className={`series-line s${s.slot}`} strokeDasharray={s.dashed ? "5 3" : undefined} />
              </svg>
              {s.label}
            </li>
          ))}
        </ul>
      )}
      <svg width={width} height={height} role="img" aria-label={ariaLabel} tabIndex={0} onKeyDown={onKey} onBlur={() => setActive(null)}>
        {ticks.map((t) => (
          <g key={t}>
            <line className="grid" x1={M.left} x2={M.left + plotW} y1={y(t)} y2={y(t)} />
            <text className="tick" x={M.left - 8} y={y(t)} dy="0.32em" textAnchor="end">
              {format(t)}
            </text>
          </g>
        ))}
        {lo <= 0 && hi >= 0 && <line className="baseline" x1={M.left} x2={M.left + plotW} y1={y(0)} y2={y(0)} />}
        {labels.map((l) => (
          <text key={l.i} className="tick" x={x(l.i)} y={height - 8} textAnchor="middle">
            {l.text}
          </text>
        ))}
        {series.map((s) => (
          <path key={s.key} className={`series-line s${s.slot}`} d={path(s.values)} strokeDasharray={s.dashed ? "6 4" : undefined} />
        ))}
        {ends.map((e) => (
          <g key={e.s.key}>
            <circle className={`series-dot s${e.s.slot}`} cx={x(e.idx)} cy={y(e.v)} r={4} />
            <text className="end-label" x={x(e.idx) + 10} y={e.y} dy="0.32em">
              {series.length > 1 ? `${e.s.label} ` : ""}
              <tspan className="end-value">{format(e.v)}</tspan>
            </text>
          </g>
        ))}
        {active !== null && (
          <>
            <line className="crosshair" x1={x(active)} x2={x(active)} y1={M.top} y2={M.top + plotH} />
            {series.map((s) =>
              s.values[active] !== null && s.values[active] !== undefined ? (
                <circle key={s.key} className={`series-dot s${s.slot}`} cx={x(active)} cy={y(s.values[active]!)} r={5} />
              ) : null,
            )}
          </>
        )}
        <rect className="hit" x={M.left} y={M.top} width={plotW} height={plotH} onPointerMove={pick} onPointerLeave={() => setActive(null)} />
      </svg>
      {active !== null && (
        <div className="tooltip" style={{ left: tipLeft, top: M.top }} role="status">
          <span className="muted">{dates[active].slice(0, 10)} UTC</span>
          {series.map((s) => (
            <span key={s.key}>
              {s.label}: <strong>{s.values[active] === null ? "n/a" : format(s.values[active]!)}</strong>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
