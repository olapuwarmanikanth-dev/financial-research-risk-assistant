"""Chronological splits, selection on training data only, walk-forward ordering, bootstrap."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from finrisk import backtest as bt
from finrisk import research

SPACE = {"fast": [5, 10, 20], "slow": [30, 60]}


def walk(n: int = 900, seed: int = 9) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0.0002, 0.012, n)))
    o = np.r_[100, c[:-1]]
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    return pd.DataFrame(
        {"open": o, "high": np.maximum(o, c) * 1.004, "low": np.minimum(o, c) * 0.996, "close": c, "volume": 1e5}, index=idx
    )


def test_split_is_chronological_and_disjoint() -> None:
    idx = walk().index
    p = research.chronological_split(idx, 0.6, 0.2)
    assert p["train"][1] < p["validation"][0] <= p["validation"][1] < p["test"][0] <= p["test"][1]
    assert p["train"][0] == idx[0] and p["test"][1] == idx[-1]
    n_train = ((idx >= p["train"][0]) & (idx <= p["train"][1])).sum()
    assert n_train == int(len(idx) * 0.6)


def test_selection_uses_training_data_only() -> None:
    bars = walk()
    a = bt.Assumptions()
    base = research.split_test(bars, "sma_cross", SPACE, a)
    later = bars.copy()
    train_end = pd.Timestamp(base["periods"]["train"][1])
    later.loc[later.index > train_end, ["open", "high", "low", "close"]] *= 1.5  # change validation + test only
    changed = research.split_test(later, "sma_cross", SPACE, a)
    assert changed["selected_params"] == base["selected_params"]
    assert changed["selected"]["train"] == base["selected"]["train"]
    assert base["trials"] == 6 and "best of 6" in base["caveat"]


def test_walk_forward_folds_move_forward_without_overlap() -> None:
    wf = research.walk_forward(walk(), "sma_cross", SPACE, bt.Assumptions(), train_bars=300, test_bars=150)
    folds = wf["folds"]
    assert len(folds) == 4
    for f in folds:
        assert f["train_period"][1] < f["test_period"][0]
    for a, b in zip(folds, folds[1:], strict=False):
        assert a["test_period"][1] < b["test_period"][0]
    assert all("total_return" in f["test"] for f in folds)


def test_cost_sensitivity_is_monotonic() -> None:
    rows = research.cost_sensitivity(walk(), "sma_cross", {"fast": 10, "slow": 30}, bt.Assumptions())
    returns = [r["total_return"] for r in rows]
    assert returns == sorted(returns, reverse=True)
    assert rows[0]["total_costs"] == 0


def test_bootstrap_is_seeded_and_brackets_the_mean() -> None:
    rets = [0.05, -0.02, 0.03, -0.01, 0.04, 0.0, -0.03]
    a = research.bootstrap_trades(rets, samples=500, seed=1)
    b = research.bootstrap_trades(rets, samples=500, seed=1)
    assert a == b
    assert a["mean_trade_return"]["p5"] < np.mean(rets) < a["mean_trade_return"]["p95"]
    assert research.bootstrap_trades([0.1])["samples"] == 0


def test_invalid_split_fractions() -> None:
    with pytest.raises(ValueError):
        research.chronological_split(walk().index, 0.8, 0.3)
