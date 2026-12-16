"""Indicator library. Every function is causal: the value at bar t uses bars 0..t only.

`tests/test_indicators.py` checks each one by hand on small series. It also runs a truncation
test: computing on bars[:k] must give exactly the first k values of computing on all bars, so a
future bar can never change a past value.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd


def simple_returns(close: pd.Series) -> pd.Series:
    return close.pct_change()


def log_returns(close: pd.Series) -> pd.Series:
    out: pd.Series = np.log(close / close.shift(1))
    return out


def sma(close: pd.Series, period: int) -> pd.Series:
    return close.rolling(period, min_periods=period).mean()


def ema(close: pd.Series, period: int) -> pd.Series:
    # Seeded with the SMA of the first `period` bars, then EMA_t = a*x_t + (1-a)*EMA_{t-1}, a = 2/(period+1).
    alpha = 2.0 / (period + 1)
    values = close.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    if len(values) >= period:
        prev = values[:period].mean()
        out[period - 1] = prev
        for i in range(period, len(values)):
            prev = alpha * values[i] + (1 - alpha) * prev
            out[i] = prev
    return pd.Series(out, index=close.index)


def _wilder(values: pd.Series, period: int) -> pd.Series:
    # Wilder smoothing: first value = mean of the first `period` values, then S_t = S_{t-1} + (x_t - S_{t-1}) / period.
    arr = values.to_numpy(dtype=float)
    out = np.full(len(arr), np.nan)
    valid = np.flatnonzero(~np.isnan(arr))
    if len(valid) >= period:
        start = valid[0]
        if not np.isnan(arr[start : start + period]).any():
            prev = arr[start : start + period].mean()
            out[start + period - 1] = prev
            for i in range(start + period, len(arr)):
                prev = prev + (arr[i] - prev) / period
                out[i] = prev
    return pd.Series(out, index=values.index)


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = _wilder(delta.clip(lower=0), period)
    loss = _wilder((-delta).clip(lower=0), period)
    rs = gain / loss
    out = 100 - 100 / (1 + rs)
    out[(loss == 0) & gain.notna()] = 100.0
    return out


def true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    prev_close = close.shift(1)
    ranges = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1)
    tr = ranges.max(axis=1)
    tr.iloc[0] = high.iloc[0] - low.iloc[0] if len(tr) else np.nan
    return tr


def atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    return _wilder(true_range(high, low, close), period)


def rolling_volatility(close: pd.Series, period: int, periods_per_year: int) -> pd.Series:
    # Sample standard deviation (ddof=1) of log returns over `period` bars, annualised by sqrt(periods_per_year).
    out: pd.Series = log_returns(close).rolling(period, min_periods=period).std(ddof=1) * np.sqrt(periods_per_year)
    return out


def bollinger(close: pd.Series, period: int = 20, k: float = 2.0) -> pd.DataFrame:
    mid = sma(close, period)
    sd = close.rolling(period, min_periods=period).std(ddof=0)
    return pd.DataFrame({"mid": mid, "upper": mid + k * sd, "lower": mid - k * sd})


def donchian(high: pd.Series, low: pd.Series, period: int) -> pd.DataFrame:
    # Channel of the *previous* `period` bars (shifted by one), so a breakout compares today with the past only.
    return pd.DataFrame(
        {
            "upper": high.shift(1).rolling(period, min_periods=period).max(),
            "lower": low.shift(1).rolling(period, min_periods=period).min(),
        }
    )


def drawdown(equity: pd.Series) -> pd.Series:
    # Fraction below the running peak: equity_t / max(equity_0..t) - 1 (0 at a new high, negative below it).
    return equity / equity.cummax() - 1


def volume_summary(volume: pd.Series, period: int = 20) -> pd.DataFrame:
    avg = volume.rolling(period, min_periods=period).mean()
    return pd.DataFrame({"avg": avg, "relative": volume / avg})


@dataclass(frozen=True)
class IndicatorSpec:
    name: str
    formula: str
    params: dict[str, Any]
    compute: Callable[..., pd.Series | pd.DataFrame]
    inputs: tuple[str, ...]


REGISTRY: dict[str, IndicatorSpec] = {
    "sma": IndicatorSpec("Simple moving average", "SMA_t = mean(close_{t-n+1..t})", {"period": 20}, sma, ("close",)),
    "ema": IndicatorSpec(
        "Exponential moving average",
        "EMA_{n-1} = SMA_n; EMA_t = a*close_t + (1-a)*EMA_{t-1}, a = 2/(n+1)",
        {"period": 20},
        ema,
        ("close",),
    ),
    "rsi": IndicatorSpec(
        "Relative strength index (Wilder)",
        "RSI = 100 - 100/(1 + AvgGain/AvgLoss), averages by Wilder smoothing over n bars",
        {"period": 14},
        rsi,
        ("close",),
    ),
    "atr": IndicatorSpec(
        "Average true range (Wilder)",
        "TR = max(H-L, |H-C_{t-1}|, |L-C_{t-1}|); ATR = Wilder average of TR over n bars",
        {"period": 14},
        atr,
        ("high", "low", "close"),
    ),
    "rolling_volatility": IndicatorSpec(
        "Rolling volatility (annualised)",
        "stdev(ln(C_t/C_{t-1}) over n bars, ddof=1) * sqrt(bars per year)",
        {"period": 20, "periods_per_year": 252},
        rolling_volatility,
        ("close",),
    ),
    "bollinger": IndicatorSpec(
        "Bollinger bands",
        "mid = SMA_n; bands = mid +/- k * population stdev over n bars",
        {"period": 20, "k": 2.0},
        bollinger,
        ("close",),
    ),
    "donchian": IndicatorSpec(
        "Donchian channel (previous bars)",
        "upper = max(high_{t-n..t-1}); lower = min(low_{t-n..t-1})",
        {"period": 20},
        donchian,
        ("high", "low"),
    ),
}


def compute(bars: pd.DataFrame, key: str, **params: Any) -> pd.Series | pd.DataFrame:
    spec = REGISTRY[key]
    args = [bars[c] for c in spec.inputs]
    return spec.compute(*args, **{**spec.params, **params})
