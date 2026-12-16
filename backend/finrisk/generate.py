# mypy: disable-error-code="index,arg-type"
# (the dirty sample edits a frame of strings cell by cell; pandas-stubs cannot type those lookups)
"""Deterministic synthetic OHLCV bars for an offline demo. Not real market data.

Prices follow a regime-switching geometric random walk (calm / trending / stressed volatility),
so the backtests have drawdowns and quiet stretches to measure. Bars are written the way many
vendor exports look: naive local timestamps of the bar *open*, with the zone declared at import.

`write_dirty_sample` copies a slice and injects known defects (listed in a JSON sidecar) so the
validation and gap audit can be shown working on data that needs it.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

COLUMNS = ["timestamp", "open", "high", "low", "close", "volume"]

# (annual drift, annual volatility); daily transition matrix rows sum to 1.
REGIMES = {"calm": (0.08, 0.12), "trend": (0.22, 0.16), "stress": (-0.35, 0.38)}
TRANSITIONS = {
    "calm": {"calm": 0.985, "trend": 0.010, "stress": 0.005},
    "trend": {"calm": 0.012, "trend": 0.983, "stress": 0.005},
    "stress": {"calm": 0.030, "trend": 0.010, "stress": 0.960},
}


@dataclass(frozen=True)
class SampleSpec:
    symbol: str = "SYNTH-A"
    timeframe: str = "1d"  # "1d" (weekdays, bar opens 09:30 local) or "1h" (24x7)
    start: date = date(2016, 1, 4)
    end: date = date(2025, 12, 31)
    start_price: float = 100.0
    seed: int = 7


def bar_times(spec: SampleSpec) -> list[datetime]:
    if spec.timeframe == "1d":
        days = pd.bdate_range(spec.start, spec.end)
        return [datetime.combine(d.date(), time(9, 30)) for d in days]
    if spec.timeframe == "1h":
        start = datetime.combine(spec.start, time(0, 0))
        hours = int((datetime.combine(spec.end, time(23, 0)) - start).total_seconds() // 3600) + 1
        return [start + timedelta(hours=h) for h in range(hours)]
    raise ValueError(f"unsupported timeframe {spec.timeframe!r}")


def generate(spec: SampleSpec) -> pd.DataFrame:
    rng = np.random.default_rng(spec.seed)
    times = bar_times(spec)
    periods_per_year = 252 if spec.timeframe == "1d" else 24 * 365
    names = list(REGIMES)
    regime = "calm"
    prev_close = spec.start_price
    rows = []
    for ts in times:
        probs = [TRANSITIONS[regime][n] for n in names]
        regime = names[int(rng.choice(len(names), p=probs))]
        mu, sigma = REGIMES[regime]
        step_sigma = sigma / math.sqrt(periods_per_year)
        drift = (mu - 0.5 * sigma**2) / periods_per_year
        gap = rng.normal(0, step_sigma * 0.25)  # overnight / between-bar gap
        open_ = prev_close * math.exp(gap)
        close = open_ * math.exp(drift + rng.normal(0, step_sigma))
        wick = abs(rng.normal(0, step_sigma * 0.6))
        high = max(open_, close) * math.exp(wick * rng.uniform(0.2, 1.0))
        low = min(open_, close) * math.exp(-wick * rng.uniform(0.2, 1.0))
        volume = int(rng.lognormal(13.5 if regime != "stress" else 14.0, 0.35))
        rows.append(
            [
                ts.isoformat(sep=" "),
                round(open_, 4),
                round(high, 4),
                round(low, 4),
                round(close, 4),
                volume,
            ]
        )
        prev_close = round(close, 4)
    return pd.DataFrame(rows, columns=COLUMNS)


def write_sample(spec: SampleSpec, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{spec.symbol}_{spec.timeframe}.csv"
    generate(spec).to_csv(path, index=False, lineterminator="\n")
    return path


def write_dirty_sample(clean: Path, folder: Path, symbol: str = "SYNTH-DIRTY") -> Path:
    """One year of the clean sample with known defects injected; defects listed in a JSON sidecar."""
    df = pd.read_csv(clean, dtype=str, keep_default_na=False)
    df = df[df["timestamp"].str.startswith("2024")].reset_index(drop=True)
    injected: list[dict[str, str]] = []

    def note(kind: str, ts: str, detail: str) -> None:
        injected.append({"kind": kind, "timestamp": ts, "detail": detail})

    # Missing interval: drop three consecutive weekdays (a gap the audit must report, not fill).
    gap = df.index[40:43]
    note(
        "missing_interval",
        df.loc[gap[0], "timestamp"],
        f"{len(gap)} weekday bars removed",
    )
    df = df.drop(gap).reset_index(drop=True)

    df.loc[60, "high"] = str(float(df.loc[60, "low"]) - 1)
    note("impossible_ohlc", str(df.loc[60, "timestamp"]), "high below low")
    df.loc[70, "close"] = str(round(float(df.loc[70, "high"]) * 1.05, 4))
    note("impossible_ohlc", str(df.loc[70, "timestamp"]), "close above high")
    df.loc[80, "close"] = "NaN"
    note("non_finite", str(df.loc[80, "timestamp"]), "close is NaN")
    df.loc[90, "volume"] = "inf"
    note("non_finite", str(df.loc[90, "timestamp"]), "volume is inf")
    df.loc[100, "volume"] = "0"
    note("zero_volume", str(df.loc[100, "timestamp"]), "volume is 0 (kept, flagged)")
    df.loc[110, "volume"] = "-500"
    note("negative_volume", str(df.loc[110, "timestamp"]), "volume is negative")
    df.loc[120, "open"] = "-3"
    note("non_positive_price", str(df.loc[120, "timestamp"]), "open is negative")
    df.loc[130, "timestamp"] = "2024-13-45 09:30:00"
    note("invalid_timestamp", "2024-13-45 09:30:00", "month 13")

    exact = df.loc[[150]]
    note("duplicate_bar", str(df.loc[150, "timestamp"]), "exact copy (dropped, flagged)")
    conflict = df.loc[[160]].copy()
    conflict["volume"] = str(int(conflict.iloc[0]["volume"]) + 1000)
    note(
        "conflicting_duplicate",
        df.loc[160, "timestamp"],
        "same timestamp, different volume (both rejected)",
    )
    df = pd.concat([df, exact, conflict]).reset_index(drop=True)

    # Out of order: swap two rows (sorted on load, flagged).
    df.iloc[[170, 171]] = df.iloc[[171, 170]].to_numpy()
    note("not_sorted", str(df.loc[170, "timestamp"]), "two rows swapped")

    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{symbol}_1d.csv"
    df.to_csv(path, index=False, lineterminator="\n")
    path.with_suffix(".injected.json").write_text(json.dumps(injected, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path
