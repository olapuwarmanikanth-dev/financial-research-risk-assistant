"""Hypothesis-testing tools: chronological splits, parameter search, walk-forward, sensitivity, bootstrap.

Rules that keep the evaluation honest:
- Periods are chronological and never overlap: train, then validation, then test. Indicators may warm up
  on earlier bars (that is the past, not leakage), but trades only open inside the period being scored.
- Parameters are chosen on the training period only. Validation shows how the choice held up. The
  test period is scored once, for the chosen parameters only.
- The number of parameter sets tried is reported with every result, because the best of many tries
  looks better than it is (multiple-testing risk).
"""

from __future__ import annotations

import itertools
import math
from dataclasses import replace
from typing import Any

import numpy as np
import pandas as pd

from finrisk import backtest as bt
from finrisk import metrics as m


def chronological_split(
    index: pd.DatetimeIndex, train: float = 0.6, validation: float = 0.2
) -> dict[str, tuple[pd.Timestamp, pd.Timestamp]]:
    if not (0 < train < 1 and 0 < validation < 1 and train + validation < 1):
        raise ValueError("need 0 < train, validation and train + validation < 1")
    n = len(index)
    a, b = int(n * train), int(n * (train + validation))
    if a < 2 or b - a < 2 or n - b < 2:
        raise ValueError("not enough bars for three periods")
    return {
        "train": (index[0], index[a - 1]),
        "validation": (index[a], index[b - 1]),
        "test": (index[b], index[n - 1]),
    }


def grid(space: dict[str, list[Any]]) -> list[dict[str, Any]]:
    keys = sorted(space)
    return [dict(zip(keys, combo, strict=True)) for combo in itertools.product(*(space[k] for k in keys))]


def _score(
    bars: pd.DataFrame, strategy: str, params: dict[str, Any], a: bt.Assumptions, start: pd.Timestamp, end: pd.Timestamp
) -> dict[str, float | None]:
    sig = bt.signals_for(bars.loc[:end], strategy, params)  # bars after `end` are never seen
    res = bt.run(bars.loc[:end], sig, a, start=start, end=end)
    s = m.compute(res, a.initial_capital, a.periods_per_year)["strategy"]
    return {k: s[k] for k in ("total_return", "sharpe", "max_drawdown", "trade_count", "win_rate", "profit_factor")}


def _key(x: dict[str, float | None]) -> float:
    v = x.get("sharpe")
    return -math.inf if v is None else v


def split_test(
    bars: pd.DataFrame, strategy: str, space: dict[str, list[Any]], a: bt.Assumptions, train: float = 0.6, validation: float = 0.2
) -> dict[str, Any]:
    periods = chronological_split(pd.DatetimeIndex(bars.index), train, validation)
    trials = []
    for params in grid(space):
        try:
            tr = _score(bars, strategy, params, a, *periods["train"])
        except ValueError:
            continue  # invalid combination (for example fast >= slow)
        trials.append({"params": params, "train": tr})
    if not trials:
        raise ValueError("no valid parameter combination")
    for t in trials:
        t["validation"] = _score(bars, strategy, t["params"], a, *periods["validation"])
    best = max(trials, key=lambda t: _key(t["train"]))
    test = _score(bars, strategy, best["params"], a, *periods["test"])
    tv = [
        (t["train"]["sharpe"], t["validation"]["sharpe"])
        for t in trials
        if t["train"]["sharpe"] is not None and t["validation"]["sharpe"] is not None
    ]
    rank_corr = float(pd.DataFrame(tv).corr(method="spearman").to_numpy()[0, 1]) if len(tv) >= 3 else None
    sel = {"train": best["train"], "validation": best["validation"], "test": test}
    thin = [k for k, v in sel.items() if (v["trade_count"] or 0) < 10]
    caveat = (
        f"The selected parameters are the best of {len(trials)} tries on the training period, so their training "
        "result is biased upward. Judge them on the validation and test periods; even those are a single history."
    )
    if thin:
        caveat += f" Fewer than 10 trades in: {', '.join(thin)}; those period results say little either way."
    return {
        "periods": {k: [v[0].isoformat(), v[1].isoformat()] for k, v in periods.items()},
        "selection_rule": "highest Sharpe ratio on the training period",
        "trials": len(trials),
        "selected_params": best["params"],
        "selected": sel,
        "all_trials": trials,
        "train_validation_rank_correlation": None if rank_corr is None or math.isnan(rank_corr) else rank_corr,
        "caveat": caveat,
    }


def walk_forward(
    bars: pd.DataFrame, strategy: str, space: dict[str, list[Any]], a: bt.Assumptions, train_bars: int = 756, test_bars: int = 252
) -> dict[str, Any]:
    folds: list[dict[str, Any]] = []
    start = 0
    combos = grid(space)
    while start + train_bars + test_bars <= len(bars):
        tr = (bars.index[start], bars.index[start + train_bars - 1])
        te = (bars.index[start + train_bars], bars.index[start + train_bars + test_bars - 1])
        scored = []
        for params in combos:
            try:
                scored.append((params, _score(bars, strategy, params, a, *tr)))
            except ValueError:
                continue
        params, train_score = max(scored, key=lambda x: _key(x[1]))
        test_score = _score(bars, strategy, params, a, *te)
        folds.append(
            {
                "train_period": [tr[0].isoformat(), tr[1].isoformat()],
                "test_period": [te[0].isoformat(), te[1].isoformat()],
                "params": params,
                "train_sharpe": train_score["sharpe"],
                "test": test_score,
            }
        )
        start += test_bars
    if not folds:
        raise ValueError("not enough bars for one walk-forward fold")
    compounded = float(np.prod([1 + (f["test"]["total_return"] or 0) for f in folds]) - 1)
    return {
        "train_bars": train_bars,
        "test_bars": test_bars,
        "trials_per_fold": len(combos),
        "folds": folds,
        "out_of_sample_compounded_return": compounded,
        "positive_folds": sum(1 for f in folds if (f["test"]["total_return"] or 0) > 0),
    }


def cost_sensitivity(
    bars: pd.DataFrame,
    strategy: str,
    params: dict[str, Any],
    a: bt.Assumptions,
    multipliers: tuple[float, ...] = (0, 0.5, 1, 2, 4),
) -> list[dict[str, Any]]:
    out = []
    for k in multipliers:
        scaled = replace(a, commission_bps=a.commission_bps * k, spread_bps=a.spread_bps * k, slippage_bps=a.slippage_bps * k)
        res = bt.run(bars, bt.signals_for(bars, strategy, params), scaled)
        s = m.compute(res, a.initial_capital, a.periods_per_year)["strategy"]
        out.append({"cost_multiplier": k, "total_return": s["total_return"], "sharpe": s["sharpe"], "total_costs": s["total_costs"]})
    return out


def parameter_sensitivity(bars: pd.DataFrame, strategy: str, space: dict[str, list[Any]], a: bt.Assumptions) -> list[dict[str, Any]]:
    out = []
    for params in grid(space):
        try:
            res = bt.run(bars, bt.signals_for(bars, strategy, params), a)
        except ValueError:
            continue
        s = m.compute(res, a.initial_capital, a.periods_per_year)["strategy"]
        out.append(
            {
                "params": params,
                "total_return": s["total_return"],
                "sharpe": s["sharpe"],
                "max_drawdown": s["max_drawdown"],
                "trade_count": s["trade_count"],
            }
        )
    return out


def bootstrap_trades(trade_returns: list[float], samples: int = 2000, seed: int = 11) -> dict[str, Any]:
    """Resample trade returns with replacement: how much of the average could be luck of the draw."""
    r = np.asarray(trade_returns, dtype=float)
    if len(r) < 2:
        return {"samples": 0, "note": "fewer than 2 trades; bootstrap not meaningful"}
    rng = np.random.default_rng(seed)
    draws = rng.choice(r, size=(samples, len(r)), replace=True)
    means = draws.mean(axis=1)
    compounded = np.prod(1 + draws, axis=1) - 1
    q = [5, 50, 95]
    return {
        "samples": samples,
        "seed": seed,
        "trades": len(r),
        "mean_trade_return": dict(zip(["p5", "p50", "p95"], map(float, np.percentile(means, q)), strict=True)),
        "compounded_return": dict(zip(["p5", "p50", "p95"], map(float, np.percentile(compounded, q)), strict=True)),
        "probability_mean_below_zero": float((means < 0).mean()),
        "note": "Assumes trades are independent and their order does not matter; real returns cluster, so this understates risk.",
    }
