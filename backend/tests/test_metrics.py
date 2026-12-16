"""Metrics against hand calculations."""

from __future__ import annotations

import math
import statistics

import pandas as pd
import pytest

from finrisk import backtest as bt
from finrisk import metrics as m


def test_curve_metrics_by_hand() -> None:
    idx = pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03", "2025-01-01"], utc=True)
    eq = pd.Series([100.0, 110.0, 99.0, 121.0], index=idx)
    r = m.curve_metrics(eq, 100.0, 252)
    rets = [0.1, -0.1, 121 / 99 - 1]
    assert r["total_return"] == pytest.approx(0.21)
    assert r["max_drawdown"] == pytest.approx(99 / 110 - 1)
    assert r["max_drawdown_bars"] == 1
    sd = statistics.stdev(rets)
    assert r["volatility"] == pytest.approx(sd * math.sqrt(252))
    assert r["sharpe"] == pytest.approx(statistics.mean(rets) / sd * math.sqrt(252))
    downside = math.sqrt(sum(min(x, 0) ** 2 for x in rets) / 3)
    assert r["sortino"] == pytest.approx(statistics.mean(rets) / downside * math.sqrt(252))
    years = (idx[-1] - idx[0]).days / 365.25
    assert r["cagr"] == pytest.approx(1.21 ** (1 / years) - 1)


def _trade(no: int, pnl: float, ret: float) -> bt.Trade:
    t = pd.Timestamp("2024-01-01", tz="UTC")
    return bt.Trade(no, t, 100, t, 100, 1, pnl + 1, 0.5, 0.25, 0.25, pnl, ret, 2, "signal")


def test_trade_metrics_by_hand() -> None:
    trades = [_trade(1, 30, 0.03), _trade(2, -10, -0.01), _trade(3, -20, -0.02), _trade(4, 50, 0.05)]
    res = bt.BacktestResult(trades=trades, equity=pd.DataFrame())
    t = m.trade_metrics(res)
    assert t["trade_count"] == 4
    assert t["win_rate"] == 0.5
    assert t["avg_win"] == 40 and t["avg_loss"] == -15
    assert t["expectancy"] == pytest.approx(12.5)
    assert t["expectancy_pct"] == pytest.approx(0.0125)
    assert t["profit_factor"] == pytest.approx(80 / 30)
    assert t["max_consecutive_losses"] == 2
    assert t["total_costs"] == pytest.approx(4.0)


def test_no_losses_means_no_profit_factor_and_no_trades_is_handled() -> None:
    res = bt.BacktestResult(trades=[_trade(1, 5, 0.01)], equity=pd.DataFrame())
    assert m.trade_metrics(res)["profit_factor"] is None
    empty = m.trade_metrics(bt.BacktestResult(trades=[], equity=pd.DataFrame()))
    assert empty["trade_count"] == 0 and empty["win_rate"] is None


def test_warnings() -> None:
    met = {
        "strategy": {"max_drawdown": -0.31, "max_consecutive_losses": 6.0, "trade_count": 12.0, "total_return": 0.1},
        "benchmark": {"total_return": 0.4},
    }
    w = m.warnings(met)  # type: ignore[arg-type]
    assert any("-31.0%" in x for x in w)
    assert any("6 consecutive" in x for x in w)
    assert any("Only 12 trades" in x for x in w)
    assert any("buying and holding" in x for x in w)
