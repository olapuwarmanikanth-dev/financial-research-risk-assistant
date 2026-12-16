"""Event-driven, long-only backtest of a research hypothesis. It never places an order anywhere.

Timing (no look-ahead):
1. Signals are computed from bars 0..t and evaluated at the close of bar t.
2. A signal fills at the open of bar t+1. The order is sized then, from equity at the close of bar t
   and the open of bar t+1.
3. After the open, a stop or target is checked against that bar's low and high. If both could have
   been hit in the same bar, the stop is assumed to fill first (conservative). If the open gaps past
   a level, the fill uses the open, not the level.
4. Equity is marked at each close. A position still open at the end of the window is closed at the
   last close (exit reason ``end_of_period``).

Costs for every fill: half the bid-ask spread, plus slippage, both adverse, plus commission on
notional. Every assumption is stored with the run.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

import numpy as np
import pandas as pd

from finrisk import indicators as ind


@dataclass(frozen=True)
class Assumptions:
    initial_capital: float = 100_000.0
    commission_bps: float = 1.0  # per fill, on notional
    spread_bps: float = 5.0  # full bid-ask spread; each fill pays half
    slippage_bps: float = 2.0  # adverse, per fill
    sizing: Literal["fixed_fraction", "risk_per_trade"] = "fixed_fraction"
    fraction: float = 1.0  # fixed_fraction: share of equity committed at entry
    risk_per_trade: float = 0.01  # risk_per_trade: equity lost if the stop is hit (needs stop_loss_pct)
    max_leverage: float = 1.0
    stop_loss_pct: float | None = None
    take_profit_pct: float | None = None
    periods_per_year: int = 252
    # Fixed by design; stored so a reader never has to guess.
    execution: str = "signal at close of bar t, fill at open of bar t+1"
    same_bar_priority: str = "stop before target"
    mode: str = "research only - no orders are sent anywhere"

    def validate(self) -> None:
        if self.initial_capital <= 0:
            raise ValueError("initial_capital must be positive")
        for name in ("commission_bps", "spread_bps", "slippage_bps"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} cannot be negative")
        if not 0 < self.max_leverage <= 2:
            raise ValueError("max_leverage must be in (0, 2]")
        if self.sizing == "fixed_fraction" and not 0 < self.fraction <= self.max_leverage:
            raise ValueError("fraction must be in (0, max_leverage]")
        if self.sizing == "risk_per_trade":
            if not self.stop_loss_pct:
                raise ValueError("risk_per_trade sizing needs stop_loss_pct")
            if not 0 < self.risk_per_trade <= 0.1:
                raise ValueError("risk_per_trade must be in (0, 0.1]")
        for name in ("stop_loss_pct", "take_profit_pct"):
            v = getattr(self, name)
            if v is not None and not 0 < v < 1:
                raise ValueError(f"{name} must be between 0 and 1")


@dataclass
class Trade:
    trade_no: int
    entry_time: pd.Timestamp
    entry_price: float  # fill, after spread and slippage
    exit_time: pd.Timestamp
    exit_price: float
    quantity: int
    gross_pnl: float  # quantity * (exit reference - entry reference)
    commission: float
    spread_cost: float
    slippage_cost: float
    net_pnl: float
    return_pct: float  # net_pnl / capital committed at entry
    bars_held: int
    exit_reason: str  # signal | stop | target | end_of_period


@dataclass
class BacktestResult:
    trades: list[Trade]
    equity: pd.DataFrame  # index ts; equity, cash, position, close, drawdown, benchmark, benchmark_drawdown
    skipped_entries: int = 0
    notes: list[str] = field(default_factory=list)

    def trades_frame(self) -> pd.DataFrame:
        return pd.DataFrame([asdict(t) for t in self.trades])


# ---------------------------------------------------------------- strategies (signals at bar close)


def _cross_up(a: pd.Series, b: pd.Series) -> pd.Series:
    return (a > b) & (a.shift(1) <= b.shift(1))


def sma_cross(bars: pd.DataFrame, fast: int = 20, slow: int = 100) -> pd.DataFrame:
    if fast >= slow:
        raise ValueError("fast must be shorter than slow")
    f, s = ind.sma(bars["close"], fast), ind.sma(bars["close"], slow)
    return pd.DataFrame({"enter": _cross_up(f, s), "exit": _cross_up(s, f)})


def rsi_reversion(bars: pd.DataFrame, period: int = 14, entry: float = 30, exit: float = 55) -> pd.DataFrame:
    if not 0 < entry < exit < 100:
        raise ValueError("need 0 < entry < exit < 100")
    r = ind.rsi(bars["close"], period)
    level_in = pd.Series(entry, index=bars.index)
    level_out = pd.Series(exit, index=bars.index)
    return pd.DataFrame({"enter": _cross_up(level_in, r), "exit": _cross_up(r, level_out)})


def breakout(bars: pd.DataFrame, entry_period: int = 55, exit_period: int = 20) -> pd.DataFrame:
    up = ind.donchian(bars["high"], bars["low"], entry_period)["upper"]
    down = ind.donchian(bars["high"], bars["low"], exit_period)["lower"]
    return pd.DataFrame({"enter": bars["close"] > up, "exit": bars["close"] < down})


STRATEGIES = {
    "sma_cross": (
        sma_cross,
        {"fast": 20, "slow": 100},
        "Enter when SMA(fast) crosses above SMA(slow); exit when it crosses back below.",
    ),
    "rsi_reversion": (
        rsi_reversion,
        {"period": 14, "entry": 30, "exit": 55},
        "Enter when RSI falls below `entry`; exit when it rises above `exit`.",
    ),
    "breakout": (
        breakout,
        {"entry_period": 55, "exit_period": 20},
        "Enter when the close exceeds the previous `entry_period`-bar high; exit below the `exit_period`-bar low.",
    ),
}


def signals_for(bars: pd.DataFrame, strategy: str, params: dict[str, Any]) -> pd.DataFrame:
    if strategy not in STRATEGIES:
        raise ValueError(f"unknown strategy {strategy!r}")
    fn, defaults, _ = STRATEGIES[strategy]
    unknown = set(params) - set(defaults)
    if unknown:
        raise ValueError(f"unknown parameters for {strategy}: {sorted(unknown)}")
    sig = fn(bars, **{**defaults, **params})  # type: ignore[operator]
    out: pd.DataFrame = sig.fillna(False).astype(bool)
    return out


# ---------------------------------------------------------------- engine


def run(
    bars: pd.DataFrame,
    signals: pd.DataFrame,
    a: Assumptions,
    start: pd.Timestamp | None = None,
    end: pd.Timestamp | None = None,
) -> BacktestResult:
    """Simulate over [start, end]. Bars before `start` only warm up the indicators (already in `signals`)."""
    a.validate()
    window = bars.loc[(bars.index >= start) if start is not None else slice(None)]
    if end is not None:
        window = window.loc[window.index <= end]
    if len(window) < 2:
        raise ValueError("the backtest window needs at least 2 bars")
    sig = signals.reindex(window.index).fillna(False).astype(bool)

    half = a.spread_bps / 2 / 1e4
    slip = a.slippage_bps / 1e4
    comm = a.commission_bps / 1e4

    o = window["open"].to_numpy(float)
    h = window["high"].to_numpy(float)
    lo = window["low"].to_numpy(float)
    c = window["close"].to_numpy(float)
    enter = sig["enter"].to_numpy(bool)
    exit_ = sig["exit"].to_numpy(bool)
    times = window.index

    cash = a.initial_capital
    qty = 0
    entry_ref = entry_fill = entry_comm = 0.0
    entry_i = -1
    stop = target = math.nan
    pending: str | None = None
    trades: list[Trade] = []
    skipped = 0
    rows = []

    def close_position(i: int, ref: float, reason: str) -> None:
        nonlocal cash, qty
        fill = ref * (1 - half - slip)
        exit_comm = qty * fill * comm
        cash += qty * fill - exit_comm
        gross = qty * (ref - entry_ref)
        spread_cost = qty * half * (entry_ref + ref)
        slip_cost = qty * slip * (entry_ref + ref)
        net = qty * (fill - entry_fill) - entry_comm - exit_comm
        trades.append(
            Trade(
                trade_no=len(trades) + 1,
                entry_time=times[entry_i],
                entry_price=entry_fill,
                exit_time=times[i],
                exit_price=fill,
                quantity=qty,
                gross_pnl=gross,
                commission=entry_comm + exit_comm,
                spread_cost=spread_cost,
                slippage_cost=slip_cost,
                net_pnl=net,
                return_pct=net / (qty * entry_fill + entry_comm),
                bars_held=i - entry_i + 1,
                exit_reason=reason,
            )
        )
        qty = 0

    prev_equity = a.initial_capital
    for i in range(len(window)):
        # 1. Orders decided at the previous close fill at this open.
        if pending == "exit" and qty > 0:
            close_position(i, o[i], "signal")
        elif pending == "enter" and qty == 0:
            ref = o[i]
            fill = ref * (1 + half + slip)
            if a.sizing == "fixed_fraction":
                budget = prev_equity * a.fraction
                n = math.floor(budget / (fill * (1 + comm)))
            else:
                assert a.stop_loss_pct is not None
                n = math.floor(prev_equity * a.risk_per_trade / (fill * a.stop_loss_pct))
            n = min(n, math.floor(prev_equity * a.max_leverage / (fill * (1 + comm))))
            if n > 0:
                qty = n
                entry_ref, entry_fill, entry_i = ref, fill, i
                entry_comm = n * fill * comm
                cash -= n * fill + entry_comm
                stop = fill * (1 - a.stop_loss_pct) if a.stop_loss_pct else math.nan
                target = fill * (1 + a.take_profit_pct) if a.take_profit_pct else math.nan
            else:
                skipped += 1
        pending = None

        # 2. Stop / target inside this bar (stop first when both are reachable).
        if qty > 0:
            if not math.isnan(stop) and lo[i] <= stop:
                close_position(i, min(o[i], stop) if i > entry_i else stop, "stop")
            elif not math.isnan(target) and h[i] >= target:
                close_position(i, max(o[i], target) if i > entry_i else target, "target")

        # 3. Last bar of the window: close out at the close.
        last = i == len(window) - 1
        if last and qty > 0:
            close_position(i, c[i], "end_of_period")

        equity = cash + qty * c[i]
        rows.append((times[i], equity, cash, qty, c[i]))
        prev_equity = equity

        # 4. Decide at this close what happens at the next open.
        if not last:
            if qty > 0 and exit_[i]:
                pending = "exit"
            elif qty == 0 and enter[i] and not exit_[i]:
                pending = "enter"

    eq = pd.DataFrame(rows, columns=["ts", "equity", "cash", "position", "close"]).set_index("ts")
    eq["drawdown"] = ind.drawdown(eq["equity"])
    bench = buy_and_hold(window, a)
    eq["benchmark"] = bench
    eq["benchmark_drawdown"] = ind.drawdown(bench)
    notes = []
    if skipped:
        notes.append(f"{skipped} entry signal(s) skipped: position size rounded down to zero shares")
    return BacktestResult(trades=trades, equity=eq, skipped_entries=skipped, notes=notes)


def buy_and_hold(window: pd.DataFrame, a: Assumptions) -> pd.Series:
    """Benchmark: buy at the first open with the same costs, hold, sell at the last close."""
    half, slip, comm = a.spread_bps / 2 / 1e4, a.slippage_bps / 1e4, a.commission_bps / 1e4
    fill = window["open"].iloc[0] * (1 + half + slip)
    n = math.floor(a.initial_capital / (fill * (1 + comm)))
    cash = a.initial_capital - n * fill * (1 + comm)
    values = cash + n * window["close"].to_numpy(float)
    last_fill = window["close"].iloc[-1] * (1 - half - slip)
    values[-1] = cash + n * last_fill * (1 - comm)
    return pd.Series(values, index=window.index)


def per_bar_returns(equity: pd.Series) -> pd.Series:
    return equity.pct_change().dropna()


def to_jsonable(x: Any) -> Any:
    if isinstance(x, pd.Timestamp):
        return x.isoformat()
    if isinstance(x, float | np.floating):
        return None if not math.isfinite(float(x)) else float(x)
    if isinstance(x, np.integer):
        return int(x)
    return x
