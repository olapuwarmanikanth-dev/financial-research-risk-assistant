"""Performance and risk metrics, computed only from a run's trades and equity curve (both persisted).

Definitions (also in docs/methodology.md):
- total_return = final equity / initial capital - 1
- cagr = (final / initial) ** (1 / years) - 1, with years = calendar days / 365.25
- volatility = stdev of per-bar equity returns (ddof=1) * sqrt(bars per year)
- sharpe = mean(per-bar return) / stdev * sqrt(bars per year), risk-free rate 0
- sortino = mean(per-bar return) / sqrt(mean(min(r, 0)^2)) * sqrt(bars per year)
- max_drawdown = min(equity / running peak - 1); its duration is the longest run of bars below a peak
- win_rate = trades with net P&L > 0 / trades; avg_win, avg_loss = mean net P&L of winners / losers
- expectancy = mean net P&L per trade (currency); expectancy_pct = mean trade return
- profit_factor = sum of winning net P&L / |sum of losing net P&L| (none when there are no losses)
- exposure = bars holding a position / bars in the window
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from finrisk.backtest import BacktestResult

UNITS = {
    "total_return": "ratio",
    "cagr": "ratio",
    "volatility": "ratio",
    "sharpe": "number",
    "sortino": "number",
    "max_drawdown": "ratio",
    "max_drawdown_bars": "bars",
    "trade_count": "trades",
    "win_rate": "ratio",
    "avg_win": "currency",
    "avg_loss": "currency",
    "expectancy": "currency",
    "expectancy_pct": "ratio",
    "profit_factor": "number",
    "exposure": "ratio",
    "max_consecutive_losses": "trades",
    "avg_bars_held": "bars",
    "total_costs": "currency",
    "final_equity": "currency",
}

DRAWDOWN_WARNING = -0.20
LOSS_STREAK_WARNING = 5
SMALL_SAMPLE = 30


def _clean(x: float) -> float | None:
    return float(x) if x is not None and math.isfinite(x) else None


def curve_metrics(equity: pd.Series, initial: float, periods_per_year: int) -> dict[str, float | None]:
    rets = equity.pct_change().dropna()
    years = (equity.index[-1] - equity.index[0]).days / 365.25
    final = float(equity.iloc[-1])
    sd = rets.std(ddof=1) if len(rets) > 1 else math.nan
    downside = math.sqrt(float(np.mean(np.minimum(rets, 0) ** 2))) if len(rets) else math.nan
    dd = equity / equity.cummax() - 1
    under = (dd < 0).astype(int).to_numpy()
    longest = run = 0
    for u in under:
        run = run + 1 if u else 0
        longest = max(longest, run)
    return {
        "final_equity": final,
        "total_return": final / initial - 1,
        "cagr": _clean((final / initial) ** (1 / years) - 1) if years > 0 and final > 0 else None,
        "volatility": _clean(sd * math.sqrt(periods_per_year)),
        "sharpe": _clean(rets.mean() / sd * math.sqrt(periods_per_year)) if sd and sd > 0 else None,
        "sortino": _clean(rets.mean() / downside * math.sqrt(periods_per_year)) if downside > 0 else None,
        "max_drawdown": float(dd.min()),
        "max_drawdown_bars": float(longest),
    }


def trade_metrics(result: BacktestResult) -> dict[str, float | None]:
    t = result.trades_frame()
    n = len(t)
    if n == 0:
        return {
            "trade_count": 0.0,
            "win_rate": None,
            "avg_win": None,
            "avg_loss": None,
            "expectancy": None,
            "expectancy_pct": None,
            "profit_factor": None,
            "max_consecutive_losses": 0.0,
            "avg_bars_held": None,
            "total_costs": 0.0,
        }
    wins = t[t["net_pnl"] > 0]["net_pnl"]
    losses = t[t["net_pnl"] <= 0]["net_pnl"]
    streak = longest = 0
    for pnl in t["net_pnl"]:
        streak = streak + 1 if pnl <= 0 else 0
        longest = max(longest, streak)
    return {
        "trade_count": float(n),
        "win_rate": len(wins) / n,
        "avg_win": _clean(wins.mean()) if len(wins) else None,
        "avg_loss": _clean(losses.mean()) if len(losses) else None,
        "expectancy": float(t["net_pnl"].mean()),
        "expectancy_pct": float(t["return_pct"].mean()),
        "profit_factor": _clean(wins.sum() / abs(losses.sum())) if len(losses) and losses.sum() < 0 else None,
        "max_consecutive_losses": float(longest),
        "avg_bars_held": float(t["bars_held"].mean()),
        "total_costs": float((t["commission"] + t["spread_cost"] + t["slippage_cost"]).sum()),
    }


def compute(result: BacktestResult, initial: float, periods_per_year: int) -> dict[str, dict[str, float | None]]:
    eq = result.equity
    strategy = {**curve_metrics(eq["equity"], initial, periods_per_year), **trade_metrics(result)}
    strategy["exposure"] = float((eq["position"] > 0).mean())
    benchmark = curve_metrics(eq["benchmark"], initial, periods_per_year)
    return {"strategy": strategy, "benchmark": benchmark}


def warnings(m: dict[str, dict[str, float | None]], notes: list[str] | None = None) -> list[str]:
    s = m["strategy"]
    out: list[str] = []
    dd = s.get("max_drawdown")
    if dd is not None and dd <= DRAWDOWN_WARNING:
        out.append(f"Max drawdown {dd:.1%}: the equity fell more than {abs(DRAWDOWN_WARNING):.0%} from a peak.")
    streak = s.get("max_consecutive_losses") or 0
    if streak >= LOSS_STREAK_WARNING:
        out.append(f"Loss streak of {int(streak)} consecutive losing trades.")
    n = int(s.get("trade_count") or 0)
    if n < SMALL_SAMPLE:
        out.append(f"Only {n} trades: too few to judge the hypothesis; results may be chance.")
    b = m["benchmark"]
    s_ret, b_ret = s.get("total_return"), b.get("total_return")
    if s_ret is not None and b_ret is not None and s_ret < b_ret:
        out.append("The strategy returned less than buying and holding over the same window, after the same costs.")
    return out + list(notes or [])


def as_rows(m: dict[str, dict[str, float | None]]) -> list[dict[str, Any]]:
    return [
        {"scope": scope, "key": k, "value": v, "unit": UNITS.get(k, "number")} for scope, values in m.items() for k, v in values.items()
    ]
