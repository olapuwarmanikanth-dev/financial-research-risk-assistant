"""Backtest engine: hand-calculated fills, costs and P&L; timing; stop/target rules; no look-ahead."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from finrisk import backtest as bt
from finrisk import store

# Costs chosen so every fill is easy to check by hand: buy fill = ref x 1.002, sell fill = ref x 0.998,
# commission 0.1% of notional.
A = bt.Assumptions(initial_capital=10_000, commission_bps=10, spread_bps=20, slippage_bps=10)


def frame(rows: list[tuple[float, float, float, float]]) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=len(rows), freq="D", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx).assign(volume=1000.0)


def signals(bars: pd.DataFrame, enter: list[int] = (), exit: list[int] = ()) -> pd.DataFrame:  # type: ignore[assignment]
    s = pd.DataFrame(False, index=bars.index, columns=["enter", "exit"])
    s.iloc[list(enter), 0] = True
    s.iloc[list(exit), 1] = True
    return s


BARS = frame(
    [
        (100, 101, 99, 100),  # t0: enter signal at the close
        (100, 103, 99, 102),  # t1: buy at the open (100)
        (102, 106, 101, 105),  # t2: exit signal at the close
        (104, 104, 100, 101),  # t3: sell at the open (104)
        (101, 102, 100, 101),  # t4
    ]
)


def test_hand_calculated_round_trip() -> None:
    res = bt.run(BARS, signals(BARS, enter=[0], exit=[2]), A)
    assert len(res.trades) == 1
    t = res.trades[0]
    # Entry: fill 100 x 1.002 = 100.2; quantity = floor(10000 / (100.2 x 1.001)) = 99.
    assert t.entry_time == BARS.index[1] and t.entry_price == pytest.approx(100.2)
    assert t.quantity == 99
    # Exit: fill 104 x 0.998 = 103.792.
    assert t.exit_time == BARS.index[3] and t.exit_price == pytest.approx(103.792)
    assert t.gross_pnl == pytest.approx(99 * (104 - 100))  # 396
    assert t.spread_cost == pytest.approx(99 * 0.001 * (100 + 104))  # 20.196
    assert t.slippage_cost == pytest.approx(99 * 0.001 * (100 + 104))  # 20.196
    assert t.commission == pytest.approx(99 * 100.2 * 0.001 + 99 * 103.792 * 0.001)  # 9.9198 + 10.275408
    assert t.net_pnl == pytest.approx(335.412792)
    assert t.net_pnl == pytest.approx(t.gross_pnl - t.spread_cost - t.slippage_cost - t.commission)
    assert t.return_pct == pytest.approx(335.412792 / (99 * 100.2 + 9.9198))
    assert t.bars_held == 3 and t.exit_reason == "signal"
    eq = res.equity["equity"]
    assert eq.iloc[0] == pytest.approx(10_000)  # no position at the signal bar's close
    assert eq.iloc[1] == pytest.approx(10_000 - 99 * 100.2 - 9.9198 + 99 * 102)
    assert eq.iloc[-1] == pytest.approx(10_000 + 335.412792)
    assert list(res.equity["position"]) == [0, 99, 99, 0, 0]


def test_signal_on_the_last_bar_is_never_filled() -> None:
    res = bt.run(BARS, signals(BARS, enter=[4]), A)
    assert res.trades == [] and res.equity["position"].max() == 0


def test_open_position_is_closed_at_the_end_of_the_window() -> None:
    res = bt.run(BARS, signals(BARS, enter=[0]), A)
    t = res.trades[-1]
    assert t.exit_reason == "end_of_period" and t.exit_time == BARS.index[-1]
    assert t.exit_price == pytest.approx(101 * 0.998)


STOP = bt.Assumptions(initial_capital=10_000, commission_bps=10, spread_bps=20, slippage_bps=10, stop_loss_pct=0.05)


def test_stop_fills_at_the_stop_level() -> None:
    bars = frame([(100, 100, 100, 100), (100, 101, 99, 100), (99, 99, 94, 95), (95, 96, 94, 95)])
    t = bt.run(bars, signals(bars, enter=[0]), STOP).trades[0]
    stop = 100.2 * 0.95  # 95.19
    assert t.exit_reason == "stop" and t.exit_time == bars.index[2]
    assert t.exit_price == pytest.approx(stop * 0.998)


def test_stop_gapped_through_fills_at_the_open() -> None:
    bars = frame([(100, 100, 100, 100), (100, 101, 99, 100), (90, 92, 89, 91), (91, 92, 90, 91)])
    t = bt.run(bars, signals(bars, enter=[0]), STOP).trades[0]
    assert t.exit_reason == "stop" and t.exit_price == pytest.approx(90 * 0.998)


def test_stop_can_trigger_on_the_entry_bar() -> None:
    bars = frame([(100, 100, 100, 100), (100, 101, 95, 96), (96, 97, 95, 96)])
    t = bt.run(bars, signals(bars, enter=[0]), STOP).trades[0]
    assert t.exit_reason == "stop" and t.bars_held == 1 and t.exit_price == pytest.approx(100.2 * 0.95 * 0.998)


def test_stop_wins_when_stop_and_target_share_a_bar() -> None:
    a = bt.Assumptions(initial_capital=10_000, stop_loss_pct=0.05, take_profit_pct=0.03)
    bars = frame([(100, 100, 100, 100), (100, 101, 99, 100), (100, 110, 90, 100), (100, 100, 100, 100)])
    assert bt.run(bars, signals(bars, enter=[0]), a).trades[0].exit_reason == "stop"


def test_target_fills_at_target_or_at_a_better_gap_open() -> None:
    target = bt.Assumptions(initial_capital=10_000, commission_bps=10, spread_bps=20, slippage_bps=10, take_profit_pct=0.03)
    level = 100.2 * 1.03
    bars = frame([(100, 100, 100, 100), (100, 101, 99, 100), (100, 104, 99, 103), (103, 103, 103, 103)])
    t = bt.run(bars, signals(bars, enter=[0]), target).trades[0]
    assert t.exit_reason == "target" and t.exit_price == pytest.approx(level * 0.998)
    gap = frame([(100, 100, 100, 100), (100, 101, 99, 100), (106, 107, 105, 106), (106, 106, 106, 106)])
    t = bt.run(gap, signals(gap, enter=[0]), target).trades[0]
    assert t.exit_price == pytest.approx(106 * 0.998)


def test_risk_per_trade_sizing() -> None:
    a = bt.Assumptions(initial_capital=10_000, sizing="risk_per_trade", risk_per_trade=0.01, stop_loss_pct=0.1)
    res = bt.run(BARS, signals(BARS, enter=[0]), a)
    fill = 100 * (1 + 0.00025 + 0.0002)
    assert res.trades[0].quantity == math.floor(10_000 * 0.01 / (fill * 0.1))  # 9 units risk ~ 1% of equity


def test_leverage_caps_risk_sizing() -> None:
    a = bt.Assumptions(initial_capital=10_000, sizing="risk_per_trade", risk_per_trade=0.05, stop_loss_pct=0.01)
    q = bt.run(BARS, signals(BARS, enter=[0]), a).trades[0].quantity
    assert q * 100 <= 10_000  # 1x leverage: risk sizing alone would ask for ~50x


def test_invalid_assumptions_are_rejected() -> None:
    with pytest.raises(ValueError, match="stop_loss_pct"):
        bt.run(BARS, signals(BARS), bt.Assumptions(sizing="risk_per_trade"))
    with pytest.raises(ValueError, match="cannot be negative"):
        bt.run(BARS, signals(BARS), bt.Assumptions(spread_bps=-1))


def random_walk(n: int = 600, seed: int = 3) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.012, n)))
    open_ = np.r_[100, close[:-1]] * np.exp(rng.normal(0, 0.002, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.004, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.004, n)))
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": 1e6}, index=idx)


@pytest.mark.parametrize("strategy", sorted(bt.STRATEGIES))
def test_no_look_ahead_future_bars_cannot_change_the_past(strategy: str) -> None:
    bars = random_walk()
    k = 400
    future = bars.copy()
    future.iloc[k:, :4] *= np.linspace(0.5, 3.0, len(bars) - k)[:, None]  # rewrite everything from bar k on
    params = {"fast": 10, "slow": 30} if strategy == "sma_cross" else {}
    a = bt.Assumptions(stop_loss_pct=0.05)
    base = bt.run(bars, bt.signals_for(bars, strategy, params), a)
    alt = bt.run(future, bt.signals_for(future, strategy, params), a)
    cutoff = bars.index[k]
    before = [t for t in base.trades if t.exit_time < cutoff]
    assert before, "fixture should produce trades before the cut-off"
    assert before == [t for t in alt.trades if t.exit_time < cutoff]
    pd.testing.assert_frame_equal(
        base.equity.loc[: bars.index[k - 1], ["equity", "position"]], alt.equity.loc[: bars.index[k - 1], ["equity", "position"]]
    )
    sig_a = bt.signals_for(bars, strategy, params).iloc[:k]
    sig_b = bt.signals_for(future, strategy, params).iloc[:k]
    pd.testing.assert_frame_equal(sig_a, sig_b)


def test_window_start_only_trades_inside_the_window() -> None:
    bars = random_walk()
    start = bars.index[300]
    res = bt.run(bars, bt.signals_for(bars, "sma_cross", {"fast": 10, "slow": 30}), bt.Assumptions(), start=start)
    assert res.equity.index[0] == start
    assert all(t.entry_time > start for t in res.trades)


def test_same_data_and_config_reproduce_exactly() -> None:
    bars = random_walk()
    a = bt.Assumptions(stop_loss_pct=0.04, take_profit_pct=0.08)
    r1 = bt.run(bars, bt.signals_for(bars, "breakout", {"entry_period": 20, "exit_period": 10}), a)
    r2 = bt.run(bars.copy(), bt.signals_for(bars.copy(), "breakout", {"entry_period": 20, "exit_period": 10}), a)
    assert r1.trades == r2.trades
    pd.testing.assert_frame_equal(r1.equity, r2.equity)
    assert store.bars_digest(bars) == store.bars_digest(bars.copy())
    changed = bars.copy()
    changed.iloc[10, 3] += 0.01
    assert store.bars_digest(changed) != store.bars_digest(bars)


def test_benchmark_pays_the_same_costs() -> None:
    res = bt.run(BARS, signals(BARS), A)
    q = math.floor(10_000 / (100.2 * 1.001))
    cash = 10_000 - q * 100.2 * 1.001
    assert res.equity["benchmark"].iloc[0] == pytest.approx(cash + q * 100)
    assert res.equity["benchmark"].iloc[-1] == pytest.approx(cash + q * 101 * 0.998 * 0.999)
