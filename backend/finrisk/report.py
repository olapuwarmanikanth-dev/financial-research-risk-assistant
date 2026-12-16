"""Deterministic research report, built only from persisted rows. The same inputs give the same bytes.

The report is assembled as blocks and rendered to Markdown and to HTML (escaped), so both formats
say the same thing. Section anchors (``run-<id>-<section>``) are the references the assistant cites.
"""

from __future__ import annotations

import html
from typing import Any

import psycopg

from finrisk import store

RISK_NOTICE = (
    "Educational research only. Hypothetical results on historical (here: synthetic) data, with the cost "
    "assumptions shown. Historical performance does not predict future results. This is not financial "
    "advice and nothing here is a recommendation to trade. No orders are placed anywhere."
)

Block = tuple[str, Any]  # ("h2", text) | ("p", text) | ("ul", [items]) | ("table", (headers, rows))

LABELS = {
    "total_return": "Total return",
    "cagr": "CAGR",
    "volatility": "Volatility (annualised)",
    "sharpe": "Sharpe ratio (rf = 0)",
    "sortino": "Sortino ratio",
    "max_drawdown": "Max drawdown",
    "max_drawdown_bars": "Longest drawdown (bars)",
    "trade_count": "Trades",
    "win_rate": "Win rate",
    "avg_win": "Average win",
    "avg_loss": "Average loss",
    "expectancy": "Expectancy per trade",
    "expectancy_pct": "Expectancy per trade (%)",
    "profit_factor": "Profit factor",
    "exposure": "Exposure (time in market)",
    "max_consecutive_losses": "Longest losing streak (trades)",
    "avg_bars_held": "Average bars held",
    "total_costs": "Total costs paid",
    "final_equity": "Final equity",
}


def fmt(value: float | None, unit: str) -> str:
    if value is None:
        return "n/a"
    if unit == "ratio":
        return f"{value:.2%}"
    if unit == "currency":
        return f"{value:,.2f}"
    if unit in ("trades", "bars"):
        return f"{value:,.0f}"
    return f"{value:.2f}"


def build(conn: psycopg.Connection, run_id: int) -> tuple[str, list[Block]]:
    run = store.get_run(conn, run_id)
    if run is None:
        raise LookupError(f"run {run_id} not found")
    met = store.get_metrics(conn, run_id)
    trades = store.get_trades(conn, run_id)
    quality = conn.execute(
        "SELECT quality_run_id, summary FROM research.data_quality_runs WHERE source_id = %s ORDER BY quality_run_id DESC LIMIT 1",
        (run["source_id"],),
    ).fetchone()
    research = conn.execute(
        "SELECT research_id, result FROM research.research_runs WHERE run_id = %s ORDER BY research_id DESC LIMIT 1",
        (run_id,),
    ).fetchone()
    a = run["assumptions"]
    period = f"{run['period_start']:%Y-%m-%d} to {run['period_end']:%Y-%m-%d} (UTC)"
    title = f"Research report: run {run_id}, {run['strategy']} on {run['symbol']} {run['timeframe']}"
    blocks: list[Block] = [
        ("notice", RISK_NOTICE),
        ("h2", f"Run [run-{run_id}-summary]"),
        (
            "table",
            (
                ["Field", "Value"],
                [
                    ["Instrument", f"{run['symbol']} ({'synthetic' if run['is_synthetic'] else 'imported'})"],
                    ["Data licence", run["license_note"]],
                    ["Timeframe", run["timeframe"]],
                    ["Period", period],
                    ["Strategy", f"{run['strategy']} ({params_text(run['params'])})"],
                    ["Hypothesis", run["description"]],
                ],
            ),
        ),
        ("h2", f"Assumptions [run-{run_id}-assumptions]"),
        (
            "table",
            (
                ["Assumption", "Value"],
                [
                    ["Initial capital", f"{a['initial_capital']:,.2f}"],
                    ["Commission", f"{a['commission_bps']} bps per fill"],
                    ["Spread", f"{a['spread_bps']} bps (half paid on each fill)"],
                    ["Slippage", f"{a['slippage_bps']} bps per fill, adverse"],
                    ["Position sizing", _sizing(a)],
                    ["Max leverage", f"{a['max_leverage']}"],
                    ["Stop loss", f"{a['stop_loss_pct']:.1%}" if a["stop_loss_pct"] else "none"],
                    ["Take profit", f"{a['take_profit_pct']:.1%}" if a["take_profit_pct"] else "none"],
                    ["Order timing", a["execution"]],
                    ["Stop and target in the same bar", a["same_bar_priority"]],
                    ["Mode", a["mode"]],
                ],
            ),
        ),
        ("h2", f"Metrics [run-{run_id}-metrics]"),
        (
            "table",
            (
                ["Metric", "Strategy", "Buy and hold"],
                [
                    [
                        label,
                        fmt(met["strategy"].get(k, {}).get("value"), met["strategy"].get(k, {}).get("unit", "")),
                        fmt(met["benchmark"][k]["value"], met["benchmark"][k]["unit"]) if k in met["benchmark"] else "",
                    ]
                    for k, label in LABELS.items()
                    if k in met["strategy"]
                ],
            ),
        ),
        ("h2", f"Warnings [run-{run_id}-warnings]"),
        ("ul", run["warnings"] or ["None triggered."]),
        ("h2", f"Trades [run-{run_id}-trades]"),
        ("p", _trade_summary(trades)),
        (
            "table",
            (
                ["#", "Entry (UTC)", "Exit (UTC)", "Qty", "Entry", "Exit", "Net P&L", "Return", "Reason"],
                [
                    [
                        t["trade_no"],
                        f"{t['entry_time']:%Y-%m-%d %H:%M}",
                        f"{t['exit_time']:%Y-%m-%d %H:%M}",
                        t["quantity"],
                        f"{t['entry_price']:.4f}",
                        f"{t['exit_price']:.4f}",
                        f"{t['net_pnl']:,.2f}",
                        f"{t['return_pct']:.2%}",
                        t["exit_reason"],
                    ]
                    for t in trades
                ],
            ),
        ),
    ]
    if quality:
        s = quality[1]
        blocks += [
            ("h2", f"Data quality [run-{run_id}-quality]"),
            (
                "p",
                f"Source {run['file_name']} (quality run {quality[0]}): {s['rows_read']} rows read, {s['bars_loaded']} bars "
                f"loaded, {s['rejected']} rejected, {s['warnings']} warnings, {s['gaps']} gaps ({s['missing_bars']} missing "
                f"bars, not filled). {s['timezone_conversion']}.",
            ),
        ]
    if research:
        blocks += _research_blocks(run_id, research[0], research[1])
    blocks += [
        ("h2", f"Limitations [run-{run_id}-limitations]"),
        (
            "ul",
            [
                "One price history. A different history, or the future, can behave differently.",
                "The data is synthetic. It has no survivorship bias but none of a real market's microstructure.",
                "Fills assume the stated spread and slippage. Real costs vary with liquidity and order size, "
                "and gaps can fill orders past their stop.",
                "Parameters chosen after looking at the data overfit it. Compare the training, validation and test results.",
                "There is no market news or macro data in this tool; nothing here reflects current events.",
            ],
        ),
        ("h2", f"Reproducibility [run-{run_id}-reproducibility]"),
        (
            "table",
            (
                ["Item", "Value"],
                [
                    ["Source file SHA-256", run["file_sha256"]],
                    ["Bars read (SHA-256)", run["bars_sha256"]],
                    ["Code version", run["code_version"]],
                    ["Processing version", run["processing_version"]],
                ],
            ),
        ),
    ]
    return title, blocks


def params_text(params: dict[str, Any]) -> str:
    return ", ".join(f"{k}={v}" for k, v in sorted(params.items()))


def _sizing(a: dict[str, Any]) -> str:
    if a["sizing"] == "fixed_fraction":
        return f"fixed fraction: {a['fraction']:.0%} of equity per entry, whole units"
    return f"risk per trade: {a['risk_per_trade']:.1%} of equity lost if the stop is hit, whole units"


def _trade_summary(trades: list[dict[str, Any]]) -> str:
    if not trades:
        return "No trades in this period."
    reasons: dict[str, int] = {}
    for t in trades:
        reasons[t["exit_reason"]] = reasons.get(t["exit_reason"], 0) + 1
    parts = ", ".join(f"{v} by {k}" for k, v in sorted(reasons.items()))
    return f"{len(trades)} trades; exits: {parts}."


def _research_blocks(run_id: int, research_id: int, r: dict[str, Any]) -> list[Block]:
    out: list[Block] = [("h2", f"Research checks [run-{run_id}-research] (research run {research_id})")]
    split = r.get("split")
    if split:
        rows = [
            [
                name,
                f"{split['periods'][name][0][:10]} to {split['periods'][name][1][:10]}",
                fmt(split["selected"][name]["total_return"], "ratio"),
                fmt(split["selected"][name]["sharpe"], "number"),
                fmt(split["selected"][name]["max_drawdown"], "ratio"),
                fmt(split["selected"][name]["trade_count"], "trades"),
            ]
            for name in ("train", "validation", "test")
        ]
        out += [
            (
                "p",
                f"Chronological split. Parameters {params_text(split['selected_params'])} chosen by {split['selection_rule']} out of "
                f"{split['trials']} combinations; the test period was scored once.",
            ),
            ("table", (["Period", "Dates", "Return", "Sharpe", "Max drawdown", "Trades"], rows)),
            ("p", split["caveat"]),
        ]
    wf = r.get("walk_forward")
    if wf:
        out.append(
            (
                "p",
                f"Walk-forward: {len(wf['folds'])} folds ({wf['train_bars']} training bars, {wf['test_bars']} test bars); "
                f"{wf['positive_folds']} of {len(wf['folds'])} test folds were positive; compounded out-of-sample return "
                f"{wf['out_of_sample_compounded_return']:.2%}.",
            )
        )
    costs = r.get("cost_sensitivity")
    if costs:
        out.append(
            (
                "table",
                (
                    ["Cost multiplier", "Return", "Sharpe", "Costs paid"],
                    [
                        [
                            f"{c['cost_multiplier']}x",
                            fmt(c["total_return"], "ratio"),
                            fmt(c["sharpe"], "number"),
                            fmt(c["total_costs"], "currency"),
                        ]
                        for c in costs
                    ],
                ),
            )
        )
    boot = r.get("bootstrap")
    if boot and boot.get("samples"):
        mt = boot["mean_trade_return"]
        out.append(
            (
                "p",
                f"Bootstrap of {boot['trades']} trade returns ({boot['samples']} resamples, seed {boot['seed']}): mean trade "
                f"return 5th-95th percentile {mt['p5']:.2%} to {mt['p95']:.2%}; probability the mean is below zero "
                f"{boot['probability_mean_below_zero']:.1%}. {boot['note']}",
            )
        )
    return out


def to_markdown(title: str, blocks: list[Block]) -> str:
    lines = [f"# {title}", ""]
    for kind, body in blocks:
        if kind == "notice":
            lines += [f"> **Risk notice.** {body}", ""]
        elif kind == "h2":
            lines += [f"## {body}", ""]
        elif kind == "p":
            lines += [str(body), ""]
        elif kind == "ul":
            lines += [f"- {item}" for item in body] + [""]
        elif kind == "table":
            headers, rows = body
            lines.append("| " + " | ".join(headers) + " |")
            lines.append("|" + "|".join("---" for _ in headers) + "|")
            lines += ["| " + " | ".join(str(c).replace("|", "\\|") for c in row) + " |" for row in rows]
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def to_html(title: str, blocks: list[Block]) -> str:
    e = html.escape
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        f"<title>{e(title)}</title>",
        "<style>body{font:15px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem;color:#1b1b1b}"
        "table{border-collapse:collapse;margin:.5rem 0 1rem}td,th{border:1px solid #ccc;padding:.25rem .5rem;text-align:left}"
        ".notice{border:2px solid #b45309;background:#fff7ed;padding:.75rem 1rem}</style>",
        "</head><body>",
        f"<h1>{e(title)}</h1>",
    ]
    for kind, body in blocks:
        if kind == "notice":
            parts.append(f'<p class="notice" role="note"><strong>Risk notice.</strong> {e(body)}</p>')
        elif kind == "h2":
            parts.append(f"<h2>{e(str(body))}</h2>")
        elif kind == "p":
            parts.append(f"<p>{e(str(body))}</p>")
        elif kind == "ul":
            parts.append("<ul>" + "".join(f"<li>{e(str(i))}</li>" for i in body) + "</ul>")
        elif kind == "table":
            headers, rows = body
            head = "".join(f"<th>{e(str(h))}</th>" for h in headers)
            rows_html = "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in row) + "</tr>" for row in rows)
            parts.append(f"<table><thead><tr>{head}</tr></thead><tbody>{rows_html}</tbody></table>")
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"


def create(conn: psycopg.Connection, run_id: int) -> dict[str, Any]:
    title, blocks = build(conn, run_id)
    out = {}
    for fmt_name, text in (("markdown", to_markdown(title, blocks)), ("html", to_html(title, blocks))):
        row = conn.execute(
            "INSERT INTO research.report_artifacts (run_id, format, content, sha256) VALUES (%s, %s, %s, encode(sha256(%s::bytea), 'hex')) "
            "RETURNING report_id, sha256",
            (run_id, fmt_name, text, text.encode()),
        ).fetchone()
        assert row is not None
        out[fmt_name] = {"report_id": row[0], "sha256": row[1]}
    conn.commit()
    return out
