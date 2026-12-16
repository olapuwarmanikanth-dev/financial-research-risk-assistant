"""Indicators against hand calculations, plus the truncation (no look-ahead) property for all of them."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from finrisk import indicators as ind

CLOSE = pd.Series([10.0, 11.0, 12.0, 11.0, 13.0, 14.0])


def test_returns() -> None:
    assert ind.simple_returns(CLOSE).iloc[1] == pytest.approx(0.1)
    assert ind.log_returns(CLOSE).iloc[1] == pytest.approx(math.log(1.1))
    assert math.isnan(ind.simple_returns(CLOSE).iloc[0])


def test_sma() -> None:
    s = ind.sma(CLOSE, 3)
    assert s.isna().sum() == 2
    assert list(s.iloc[2:]) == pytest.approx([11.0, 34 / 3, 12.0, 38 / 3])


def test_ema_seeded_with_sma() -> None:
    e = ind.ema(CLOSE, 3)  # alpha = 0.5
    assert e.iloc[2] == pytest.approx(11.0)
    assert e.iloc[3] == pytest.approx(0.5 * 11 + 0.5 * 11.0)
    assert e.iloc[4] == pytest.approx(0.5 * 13 + 0.5 * 11.0)
    assert e.iloc[5] == pytest.approx(0.5 * 14 + 0.5 * 12.0)


def test_rsi_wilder_by_hand() -> None:
    # changes: +1, +1, -1, +2, +1 ; period 3
    r = ind.rsi(CLOSE, 3)
    g0, l0 = (1 + 1 + 0) / 3, (0 + 0 + 1) / 3  # first average over changes 1..3
    assert r.iloc[3] == pytest.approx(100 - 100 / (1 + g0 / l0))
    g1, l1 = g0 + (2 - g0) / 3, l0 + (0 - l0) / 3
    assert r.iloc[4] == pytest.approx(100 - 100 / (1 + g1 / l1))
    assert r.iloc[:3].isna().all()


def test_rsi_is_100_with_no_losses() -> None:
    assert ind.rsi(pd.Series([1.0, 2, 3, 4, 5]), 3).iloc[-1] == 100.0


def test_true_range_and_atr() -> None:
    high = pd.Series([10.0, 12, 11])
    low = pd.Series([9.0, 10, 8])
    close = pd.Series([9.5, 11, 9])
    tr = ind.true_range(high, low, close)
    assert list(tr) == [1.0, 2.5, 3.0]  # bar 1: max(2, |12-9.5|, |10-9.5|); bar 2: max(3, 0, 3)
    assert ind.atr(high, low, close, 2).iloc[1] == pytest.approx(1.75)
    assert ind.atr(high, low, close, 2).iloc[2] == pytest.approx(1.75 + (3 - 1.75) / 2)


def test_rolling_volatility() -> None:
    v = ind.rolling_volatility(CLOSE, 3, 252)
    lr = np.log(CLOSE / CLOSE.shift(1)).iloc[1:4]
    assert v.iloc[3] == pytest.approx(lr.std(ddof=1) * math.sqrt(252))


def test_donchian_uses_previous_bars_only() -> None:
    high = pd.Series([1.0, 5, 2, 3, 9])
    d = ind.donchian(high, high, 2)
    assert d["upper"].iloc[3] == 5  # max of bars 1..2, not including bar 3
    assert d["upper"].iloc[4] == 3  # bar 4's own high (9) is excluded


def test_drawdown() -> None:
    dd = ind.drawdown(pd.Series([100.0, 120, 90, 130, 117]))
    assert list(dd) == pytest.approx([0, 0, -0.25, 0, -0.1])


def test_bollinger() -> None:
    b = ind.bollinger(CLOSE, 3, 2)
    window = CLOSE.iloc[3:6]
    assert b["upper"].iloc[5] == pytest.approx(window.mean() + 2 * window.std(ddof=0))


def walk(n: int = 300) -> pd.DataFrame:
    rng = np.random.default_rng(5)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    return pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1e5})


@pytest.mark.parametrize("key", sorted(ind.REGISTRY))
def test_truncation_invariance(key: str) -> None:
    """Computing on the first k bars must equal the first k values computed on all bars."""
    bars = walk()
    full = ind.compute(bars, key)
    for k in (30, 120, 250):
        part = ind.compute(bars.iloc[:k], key)
        pd.testing.assert_frame_equal(pd.DataFrame(part), pd.DataFrame(full).iloc[:k])
