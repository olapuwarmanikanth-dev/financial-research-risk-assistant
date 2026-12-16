"""Research assistant grounded in one persisted backtest run.

Default mode is deterministic: questions are matched to topics and answered from saved rows, with a
citation (report section, table, keys, period) for every value. It never fetches prices or news.

Optional LLM mode (LLM_PROVIDER=anthropic, off by default): the model gets only the same saved facts,
already formatted, and must quote values verbatim. Every number in its reply is checked against
those facts. If any number is not found, the reply is discarded and the deterministic answer is
returned with a note. The model cannot call tools, fetch data or act.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import psycopg

from finrisk import report, store

FORMULAS = {
    "total_return": "final equity / initial capital - 1",
    "cagr": "(final / initial) ^ (1 / years) - 1, years = calendar days / 365.25",
    "volatility": "standard deviation of per-bar equity returns x sqrt(bars per year)",
    "sharpe": "mean per-bar return / standard deviation x sqrt(bars per year), risk-free rate 0",
    "sortino": "mean per-bar return / downside deviation x sqrt(bars per year)",
    "max_drawdown": "the lowest value of equity / running peak - 1",
    "win_rate": "trades with positive net P&L / all trades",
    "expectancy": "mean net P&L per trade after all costs",
    "profit_factor": "sum of winning net P&L / |sum of losing net P&L|",
    "exposure": "bars with an open position / bars in the window",
    "max_consecutive_losses": "longest run of trades with net P&L <= 0",
    "trade_count": "number of closed trades",
    "total_costs": "commission + spread + slippage paid across all trades",
}

TOPICS: list[tuple[str, tuple[str, ...]]] = [
    ("max_drawdown", ("drawdown", "worst decline", "peak to trough")),
    ("sharpe", ("sharpe",)),
    ("sortino", ("sortino",)),
    ("cagr", ("cagr", "annual return", "annualised return", "annualized return", "per year")),
    ("volatility", ("volatility", "vol ")),
    ("win_rate", ("win rate", "hit rate", "how often", "winning trades")),
    ("profit_factor", ("profit factor",)),
    ("expectancy", ("expectancy", "average trade", "per trade")),
    ("exposure", ("exposure", "time in market", "time in the market")),
    ("max_consecutive_losses", ("losing streak", "loss streak", "consecutive loss")),
    ("trade_count", ("how many trades", "number of trades", "trade count")),
    ("total_costs", ("cost", "fee", "commission", "slippage", "spread")),
    ("total_return", ("total return", "return", "performance", "make money", "profit")),
]

UNAVAILABLE = (
    "news",
    "headline",
    "macro",
    "economy",
    "interest rate",
    "earnings",
    "today",
    "right now",
    "current price",
    "live",
    "latest price",
    "tomorrow",
    "next week",
    "forecast",
    "predict",
    "will it",
    "going to",
)
ADVICE = ("should i", "buy", "sell", "recommend", "invest", "place an order", "place order", "trade it", "broker")


@dataclass
class Citation:
    ref: str
    table: str
    keys: list[str]
    period: str


@dataclass
class Answer:
    answer: str
    citations: list[Citation] = field(default_factory=list)
    refused: bool = False
    source: str = "deterministic"
    note: str | None = None


class LLMProvider(Protocol):
    def complete(self, system: str, user: str) -> str: ...


def _period(run: dict[str, Any]) -> str:
    return f"{run['period_start']:%Y-%m-%d} to {run['period_end']:%Y-%m-%d} UTC"


def _value(met: dict[str, dict[str, dict[str, Any]]], scope: str, key: str) -> str:
    item = met[scope].get(key)
    return report.fmt(item["value"], item["unit"]) if item else "n/a"


def facts(conn: psycopg.Connection, run_id: int) -> dict[str, Any]:
    run = store.get_run(conn, run_id)
    if run is None:
        raise LookupError(f"run {run_id} not found")
    met = store.get_metrics(conn, run_id)
    research = conn.execute(
        "SELECT research_id, result FROM research.research_runs WHERE run_id = %s ORDER BY research_id DESC LIMIT 1", (run_id,)
    ).fetchone()
    quality = conn.execute(
        "SELECT quality_run_id, summary FROM research.data_quality_runs WHERE source_id = %s ORDER BY quality_run_id DESC LIMIT 1",
        (run["source_id"],),
    ).fetchone()
    trades = store.get_trades(conn, run_id)
    return {"run": run, "metrics": met, "research": research, "quality": quality, "trades": trades}


def answer(conn: psycopg.Connection, run_id: int, question: str) -> Answer:
    f = facts(conn, run_id)
    return deterministic(f, question)


def deterministic(f: dict[str, Any], question: str) -> Answer:
    run, met = f["run"], f["metrics"]
    rid = run["run_id"]
    period = _period(run)
    q = " " + question.lower().strip() + " "

    def has(words: tuple[str, ...], text: str) -> bool:
        return any(re.search(rf"\b{re.escape(w.strip())}\b", text) for w in words)

    # "buy and hold" is the benchmark, not a request for advice.
    advice_text = q.replace("buy and hold", "").replace("buy-and-hold", "")
    if has(UNAVAILABLE, q):
        return Answer(
            "That information is not available here. This tool has no market news, macro data or live prices, and "
            f"it does not forecast. I can only describe run {rid}'s saved results for {run['symbol']} ({period}), "
            "which come from historical, synthetic data.",
            refused=True,
        )
    if has(ADVICE, advice_text):
        return Answer(
            "I can't give trading or investment advice, and this tool cannot place orders. Historical results do not "
            f"predict future results. I can explain run {rid}'s saved metrics, assumptions and limitations.",
            refused=True,
        )

    explain = any(w in q for w in ("how is", "how do you", "formula", "calculated", "what is", "what does", "explain", "define"))
    if "assumption" in q or "sizing" in q or "stop" in q or "slippage assum" in q or "timing" in q:
        a = run["assumptions"]
        text = (
            f"Run {rid} assumed {a['commission_bps']} bps commission and {a['slippage_bps']} bps slippage per fill, and "
            f"a {a['spread_bps']} bps spread (half paid on each fill). Position sizing: {report._sizing(a)}. Stop loss: "
            f"{f'{a["stop_loss_pct"]:.1%}' if a['stop_loss_pct'] else 'none'}; take profit: "
            f"{f'{a["take_profit_pct"]:.1%}' if a['take_profit_pct'] else 'none'}. Timing: {a['execution']}; "
            f"{a['same_bar_priority']} when both are reachable in one bar."
        )
        return Answer(text, [Citation(f"run-{rid}-assumptions", "research.backtest_runs.assumptions", sorted(a), period)])

    if any(w in q for w in ("benchmark", "buy and hold", "buy-and-hold", "compare", "versus", " vs ")):
        keys = ["total_return", "max_drawdown", "sharpe"]
        parts = [f"{report.LABELS[k].lower()} {_value(met, 'strategy', k)} vs {_value(met, 'benchmark', k)}" for k in keys]
        return Answer(
            f"Run {rid} against buying and holding {run['symbol']} over the same period, with the same costs: " + "; ".join(parts) + ".",
            [
                Citation(
                    f"run-{rid}-metrics",
                    "research.metrics",
                    [f"strategy.{k}" for k in keys] + [f"benchmark.{k}" for k in keys],
                    period,
                )
            ],
        )

    if any(w in q for w in ("quality", "gap", "missing", "invalid", "rejected", "bad data")):
        if not f["quality"]:
            return Answer("No data-quality run is stored for this data source.")
        qid, s = f["quality"]
        return Answer(
            f"The data behind run {rid} ({run['file_name']}) had {s['rows_read']} rows; {s['bars_loaded']} bars were loaded, "
            f"{s['rejected']} rejected and {s['warnings']} flagged. The gap audit found {s['gaps']} gaps "
            f"({s['missing_bars']} missing bars), which were not filled.",
            [Citation(f"run-{rid}-quality", "research.data_quality_runs", [f"quality_run_id={qid}"], period)],
        )

    if any(
        w in q
        for w in (
            "overfit",
            "out of sample",
            "out-of-sample",
            "validation",
            "walk forward",
            "walk-forward",
            "test period",
            "robust",
            "bootstrap",
        )
    ):
        if not f["research"]:
            return Answer(
                f"No research checks (split, walk-forward, sensitivity, bootstrap) are saved for run {rid} yet. Run them on "
                "the Research page first; until then I can't say how the result holds up out of sample."
            )
        resid, r = f["research"]
        bits = []
        sp = r.get("split")
        if sp:
            sel = sp["selected"]
            bits.append(
                f"The chosen parameters {report.params_text(sp['selected_params'])} (best of {sp['trials']} on training) "
                f"returned {report.fmt(sel['train']['total_return'], 'ratio')} on training, "
                f"{report.fmt(sel['validation']['total_return'], 'ratio')} "
                f"on validation and {report.fmt(sel['test']['total_return'], 'ratio')} on the test period"
            )
        wf = r.get("walk_forward")
        if wf:
            bits.append(f"{wf['positive_folds']} of {len(wf['folds'])} walk-forward test folds were positive")
        boot = r.get("bootstrap")
        if boot and boot.get("samples"):
            bits.append(
                f"the bootstrap puts a {report.fmt(boot['probability_mean_below_zero'], 'ratio')} probability on the mean "
                "trade return being below zero"
            )
        return Answer(
            "; ".join(bits) + ". " + (sp["caveat"] if sp else ""),
            [Citation(f"run-{rid}-research", "research.research_runs", [f"research_id={resid}"], period)],
        )

    if any(w in q for w in ("warning", "risk", "danger", "concern")):
        warns = run["warnings"] or []
        text = "Warnings for run {}: {}".format(rid, " ".join(warns)) if warns else f"No warnings were triggered for run {rid}."
        return Answer(text, [Citation(f"run-{rid}-warnings", "research.backtest_runs.warnings", ["warnings"], period)])

    if any(w in q for w in ("best trade", "worst trade", "biggest loss", "largest loss", "biggest win", "largest win")):
        trades = f["trades"]
        if not trades:
            return Answer(f"Run {rid} has no trades.")
        best = max(trades, key=lambda t: t["net_pnl"])
        worst = min(trades, key=lambda t: t["net_pnl"])
        return Answer(
            f"Best trade: #{best['trade_no']} ({best['entry_time']:%Y-%m-%d} to {best['exit_time']:%Y-%m-%d}), net "
            f"{best['net_pnl']:,.2f} ({best['return_pct']:.2%}). Worst trade: #{worst['trade_no']} ({worst['entry_time']:%Y-%m-%d} "
            f"to {worst['exit_time']:%Y-%m-%d}), net {worst['net_pnl']:,.2f} ({worst['return_pct']:.2%}), exit by {worst['exit_reason']}.",
            [
                Citation(
                    f"run-{rid}-trades",
                    "research.trades",
                    [f"trade_no={best['trade_no']}", f"trade_no={worst['trade_no']}"],
                    period,
                )
            ],
        )

    for key, words in TOPICS:
        if any(w in q for w in words):
            value = _value(met, "strategy", key)
            text = f"{report.LABELS[key]} for run {rid} ({period}): {value}."
            if key in met["benchmark"]:
                text += f" Buy and hold over the same period: {_value(met, 'benchmark', key)}."
            if explain or key in FORMULAS:
                text += f" Formula: {FORMULAS.get(key, 'see the methodology document')}."
            return Answer(text, [Citation(f"run-{rid}-metrics", "research.metrics", [f"strategy.{key}"], period)])

    return Answer(
        f"I can only answer from run {rid}'s saved results. Try asking about: return, CAGR, volatility, Sharpe, "
        "drawdown, win rate, expectancy, profit factor, exposure, losing streak, costs, assumptions, the benchmark, "
        "data quality, out-of-sample checks, warnings, or the best and worst trades."
    )


# ---------------------------------------------------------------- optional LLM summary

SYSTEM_PROMPT = (
    "You explain one saved backtest to a reader. Use only the facts in the user message. Quote every number exactly as "
    "written there; do not compute, round or invent numbers, prices, trades or news. If something is not in the facts, "
    "say it is not available. Do not give investment advice or predictions. End with the reference tags you used, "
    "for example [run-3-metrics]."
)

NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?%?")


def fact_sheet(f: dict[str, Any]) -> str:
    run, met = f["run"], f["metrics"]
    rid = run["run_id"]
    lines = [
        f"[run-{rid}-summary] run {rid}: {run['strategy']} on {run['symbol']} {run['timeframe']}, {_period(run)}",
        f"[run-{rid}-metrics]",
    ]
    for scope in ("strategy", "benchmark"):
        for key, item in sorted(met[scope].items()):
            lines.append(f"{scope}.{key} = {report.fmt(item['value'], item['unit'])}")
    lines.append(f"[run-{rid}-warnings] " + (" ".join(run["warnings"]) or "none"))
    a = run["assumptions"]
    lines.append(
        f"[run-{rid}-assumptions] commission {a['commission_bps']} bps, spread {a['spread_bps']} bps, slippage "
        f"{a['slippage_bps']} bps; {a['execution']}"
    )
    return "\n".join(lines)


def ungrounded_numbers(text: str, sheet: str) -> list[str]:
    allowed = {n.rstrip("%").replace(",", "") for n in NUMBER.findall(sheet)}
    found = [n for n in NUMBER.findall(text) if n.rstrip("%").replace(",", "") not in allowed]
    return found


def llm_answer(conn: psycopg.Connection, run_id: int, question: str, provider: LLMProvider) -> Answer:
    f = facts(conn, run_id)
    fallback = deterministic(f, question)
    if fallback.refused:
        return fallback  # never send advice/news questions to a model
    sheet = fact_sheet(f)
    try:
        text = provider.complete(SYSTEM_PROMPT, f"Facts:\n{sheet}\n\nQuestion: {question}")
    except Exception as exc:  # noqa: BLE001 - any provider failure falls back to the deterministic answer
        fallback.note = f"LLM summary unavailable ({type(exc).__name__}); deterministic answer shown."
        return fallback
    bad = ungrounded_numbers(text, sheet)
    if bad:
        fallback.note = f"LLM summary rejected: it contained values not in the saved results ({', '.join(bad[:5])})."
        return fallback
    rid = run_id
    cites = [
        Citation(f"run-{rid}-{s}", "research", [], _period(f["run"]))
        for s in ("metrics", "warnings", "assumptions")
        if f"[run-{rid}-{s}]" in text
    ]
    return Answer(text, cites or fallback.citations, source="llm")


class AnthropicProvider:
    """Calls the Anthropic Messages API. Used only when LLM_PROVIDER=anthropic and credentials are configured."""

    def __init__(self, model: str) -> None:
        import anthropic  # optional dependency: pip install ".[llm]"

        self.client = anthropic.Anthropic()
        self.model = model

    def complete(self, system: str, user: str) -> str:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=1500,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            thinking={"type": "adaptive"},
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        if response.stop_reason == "refusal":
            raise RuntimeError("model declined")
        return "".join(block.text for block in response.content if block.type == "text")
