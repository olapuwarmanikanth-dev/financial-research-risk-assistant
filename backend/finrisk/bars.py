"""Import and validate OHLCV bars.

Policy (also in docs/methodology.md):
- Timestamps are the bar *open* time. Naive timestamps are interpreted in the declared source time
  zone, then converted to UTC; timestamps that carry an offset are converted using that offset. The
  source zone and the conversion applied are stored with the import.
- Local times that do not exist or are ambiguous (DST changes) are rejected, never guessed.
- Rejected bars are left out; nothing is filled in. Missing intervals are reported by the gap audit.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np
import pandas as pd

REQUIRED = ["timestamp", "open", "high", "low", "close", "volume"]
TIMEFRAMES = {"1d": pd.Timedelta(days=1), "1h": pd.Timedelta(hours=1)}
# Expected-bar calendars for the gap audit. No exchange holiday calendar is applied (documented).
CALENDARS = {"1d": "weekdays", "1h": "24x7"}
EXTREME_MOVE = 0.25  # |close-to-close return| above this is flagged (kept)


class ImportRejected(ValueError):
    """The file as a whole cannot be used (wrong columns, unknown zone, too large)."""


@dataclass
class Issue:
    rule: str
    severity: str  # "rejected" (bar left out) or "warning" (bar kept, flagged)
    row: int | None  # 1-based data row in the source file; None for file-level issues
    timestamp: str | None
    detail: str


@dataclass
class Gap:
    after: str  # last bar before the gap (UTC ISO)
    before: str  # first bar after the gap (UTC ISO)
    missing_bars: int


@dataclass
class ImportResult:
    bars: pd.DataFrame  # index: UTC open time; columns open, high, low, close, volume
    issues: list[Issue]
    gaps: list[Gap]
    meta: dict[str, Any] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        by_rule: dict[str, int] = {}
        for i in self.issues:
            by_rule[f"{i.severity}:{i.rule}"] = by_rule.get(f"{i.severity}:{i.rule}", 0) + 1
        return {
            **self.meta,
            "bars_loaded": len(self.bars),
            "rejected": len({i.row for i in self.issues if i.severity == "rejected" and i.row is not None}),
            "warnings": sum(1 for i in self.issues if i.severity == "warning"),
            "gaps": len(self.gaps),
            "missing_bars": sum(g.missing_bars for g in self.gaps),
            "issues_by_rule": by_rule,
        }

    def issues_json(self) -> list[dict[str, Any]]:
        return [asdict(i) for i in self.issues]

    def gaps_json(self) -> list[dict[str, Any]]:
        return [asdict(g) for g in self.gaps]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ImportRejected(f"unknown time zone {name!r}") from exc


def _to_utc(raw: pd.Series, zone: str) -> tuple[pd.Series, pd.Series, str]:
    """Parse timestamps; return (utc times or NaT, reason per bad row, conversion description)."""
    reasons = pd.Series("", index=raw.index, dtype=object)
    has_offset = raw.str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", regex=True)
    parsed = pd.Series(pd.NaT, index=raw.index, dtype="datetime64[ns, UTC]")
    if has_offset.any():
        with_offset = pd.to_datetime(raw[has_offset], utc=True, errors="coerce", format="ISO8601")
        parsed.loc[has_offset] = with_offset
    naive_mask = ~has_offset
    if naive_mask.any():
        naive = pd.to_datetime(raw[naive_mask], errors="coerce", format="ISO8601")
        local = naive.dt.tz_localize(zone, ambiguous="NaT", nonexistent="NaT")
        unresolved = naive.notna() & local.isna()
        reasons.loc[unresolved[unresolved].index] = f"local time is ambiguous or does not exist in {zone} (DST)"
        parsed.loc[naive_mask] = local.dt.tz_convert("UTC")
    bad = parsed.isna() & (reasons == "")
    reasons.loc[bad[bad].index] = "not a valid ISO 8601 timestamp"
    if has_offset.all():
        how = "timestamps carried UTC offsets; converted to UTC"
    elif not has_offset.any():
        how = f"naive timestamps interpreted as {zone}; converted to UTC"
    else:
        how = f"mixed: offsets used where present, otherwise interpreted as {zone}; converted to UTC"
    return parsed, reasons, how


def read_bars(
    data: bytes,
    *,
    source_timezone: str,
    timeframe: str,
    max_rows: int | None = None,
) -> ImportResult:
    if timeframe not in TIMEFRAMES:
        raise ImportRejected(f"timeframe must be one of {sorted(TIMEFRAMES)}")
    _zone(source_timezone)
    try:
        df = pd.read_csv(io.BytesIO(data), dtype=str, keep_default_na=False, na_filter=False)
    except (pd.errors.ParserError, UnicodeDecodeError) as exc:
        raise ImportRejected(f"not a readable CSV file: {exc}") from exc
    df.columns = [c.strip().lower() for c in df.columns]
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise ImportRejected(f"missing columns: {', '.join(missing)}")
    if max_rows is not None and len(df) > max_rows:
        raise ImportRejected(f"{len(df)} rows exceeds the limit of {max_rows}")
    df = df[REQUIRED].apply(lambda s: s.str.strip())
    df["row"] = np.arange(1, len(df) + 1)

    issues: list[Issue] = []
    rejected = pd.Series(False, index=df.index)

    def flag(mask: pd.Series, rule: str, severity: str, detail: pd.Series | str) -> None:
        for idx in mask[mask].index:
            text = detail if isinstance(detail, str) else str(detail.loc[idx])
            issues.append(
                Issue(
                    rule,
                    severity,
                    int(df.loc[idx, "row"]),
                    str(df.loc[idx, "timestamp"]),
                    text,
                )
            )
        if severity == "rejected":
            rejected.loc[mask[mask].index] = True

    ts, reasons, how = _to_utc(df["timestamp"], source_timezone)
    flag(ts.isna(), "invalid_timestamp", "rejected", reasons)

    nums = {c: pd.to_numeric(df[c], errors="coerce") for c in ["open", "high", "low", "close", "volume"]}
    for col, values in nums.items():
        literal_bad = values.isna() & ~df[col].str.lower().isin(["nan", "inf", "-inf", "infinity", "-infinity"])
        flag(literal_bad, "invalid_number", "rejected", f"{col} is not a number")
        flag(
            ~literal_bad & ~np.isfinite(values.fillna(np.nan)),
            "non_finite",
            "rejected",
            f"{col} is NaN or infinite",
        )
    finite = pd.concat(nums, axis=1).apply(lambda s: np.isfinite(s)).all(axis=1)
    o, h, lo, c, v = (nums[k] for k in ["open", "high", "low", "close", "volume"])
    prices = pd.concat([o, h, lo, c], axis=1)
    flag(
        finite & (prices <= 0).any(axis=1),
        "non_positive_price",
        "rejected",
        "a price is zero or negative",
    )
    positive = finite & (prices > 0).all(axis=1)
    impossible = positive & ((h < lo) | (h < pd.concat([o, c], axis=1).max(axis=1)) | (lo > pd.concat([o, c], axis=1).min(axis=1)))
    flag(
        impossible,
        "impossible_ohlc",
        "rejected",
        "high/low do not bound open and close",
    )
    flag(finite & (v < 0), "negative_volume", "rejected", "volume is negative")
    flag(finite & (v == 0), "zero_volume", "warning", "volume is zero (kept)")

    # Duplicates by timestamp: exact copies keep the first; conflicting copies are all rejected.
    good_ts = ts.notna()
    dup_ts = ts[good_ts].duplicated(keep=False)
    for stamp in ts[good_ts][dup_ts].unique():
        idx = ts[ts == stamp].index
        values_same = df.loc[idx, ["open", "high", "low", "close", "volume"]].drop_duplicates().shape[0] == 1
        if values_same:
            flag(
                pd.Series(df.index.isin(idx[1:]), index=df.index),
                "duplicate_bar",
                "rejected",
                "exact duplicate of an earlier bar (first kept)",
            )
        else:
            flag(
                pd.Series(df.index.isin(idx), index=df.index),
                "conflicting_duplicate",
                "rejected",
                "same timestamp with different values (all copies rejected)",
            )

    order_ok = ts[good_ts].is_monotonic_increasing
    if not order_ok:
        out_of_place = int((ts[good_ts].diff() < pd.Timedelta(0)).sum())
        issues.append(
            Issue(
                "not_sorted",
                "warning",
                None,
                None,
                f"file is not in time order ({out_of_place} rows out of place); sorted on import",
            )
        )

    keep = ~rejected
    bars = pd.DataFrame(
        {
            "open": o[keep],
            "high": h[keep],
            "low": lo[keep],
            "close": c[keep],
            "volume": v[keep],
        },
    )
    bars.index = pd.DatetimeIndex(ts[keep], name="ts")
    bars = bars.sort_index()

    moves = bars["close"].pct_change().abs()
    for stamp in moves[moves > EXTREME_MOVE].index:
        issues.append(
            Issue(
                "extreme_move",
                "warning",
                None,
                stamp.isoformat(),
                f"close moved {moves[stamp]:.1%} from the previous bar (kept)",
            )
        )

    gaps = gap_audit(pd.DatetimeIndex(bars.index), timeframe, source_timezone)
    first = bars.index.min() if len(bars) else None
    last = bars.index.max() if len(bars) else None
    meta = {
        "rows_read": len(df),
        "timeframe": timeframe,
        "calendar": CALENDARS[timeframe],
        "source_timezone": source_timezone,
        "timezone_conversion": how,
        "first_bar_utc": first.isoformat() if first is not None else None,
        "last_bar_utc": last.isoformat() if last is not None else None,
    }
    return ImportResult(bars=bars, issues=issues, gaps=gaps, meta=meta)


def expected_bars(start: pd.Timestamp, end: pd.Timestamp, timeframe: str, zone: str) -> pd.DatetimeIndex:
    """Bars the calendar expects between two existing bars (inclusive), as UTC open times."""
    if timeframe == "1h":
        return pd.date_range(start, end, freq="1h")
    # Daily: one bar per local weekday at the same local open time as `start`.
    tz = _zone(zone)
    s_local = start.tz_convert(tz)
    days = pd.bdate_range(s_local.date(), end.tz_convert(tz).date())
    opens = [pd.Timestamp(datetime.combine(d.date(), s_local.time()), tz=tz) for d in days]
    return pd.DatetimeIndex(opens).tz_convert("UTC")


def gap_audit(index: pd.DatetimeIndex, timeframe: str, zone: str) -> list[Gap]:
    """Report every run of expected bars that is missing. Nothing is filled."""
    if len(index) < 2:
        return []
    gaps: list[Gap] = []
    step = TIMEFRAMES[timeframe]
    stamps = list(index)
    for prev, nxt in zip(stamps, stamps[1:], strict=False):
        if timeframe == "1h" and nxt - prev == step:
            continue
        if timeframe == "1d" and (nxt - prev) <= pd.Timedelta(days=1, hours=2):
            continue
        expected = expected_bars(prev, nxt, timeframe, zone)
        if timeframe == "1d":
            # Compare on local dates: DST shifts the UTC open time by an hour.
            tz = _zone(zone)
            exp_days = {t.tz_convert(tz).date() for t in expected}
            missing = len(exp_days - {prev.tz_convert(tz).date(), nxt.tz_convert(tz).date()})
        else:
            missing = len(expected) - 2
        if missing > 0:
            gaps.append(Gap(prev.isoformat(), nxt.isoformat(), missing))
    return gaps
