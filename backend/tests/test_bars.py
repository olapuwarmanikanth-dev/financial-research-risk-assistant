"""Import validation, time zones and the gap audit."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from finrisk.bars import ImportRejected, gap_audit, read_bars
from finrisk.generate import SampleSpec, generate, write_dirty_sample, write_sample

HEADER = "timestamp,open,high,low,close,volume\n"


def csv(*rows: str) -> bytes:
    return (HEADER + "\n".join(rows) + "\n").encode()


def test_clean_sample_has_no_issues(tmp_path: Path) -> None:
    path = write_sample(SampleSpec(), tmp_path)
    r = read_bars(path.read_bytes(), source_timezone="America/New_York", timeframe="1d")
    assert r.issues == [] and r.gaps == []
    assert len(r.bars) == r.meta["rows_read"] == 2608


def test_sample_is_deterministic(tmp_path: Path) -> None:
    a = write_sample(SampleSpec(), tmp_path / "a").read_bytes()
    b = write_sample(SampleSpec(), tmp_path / "b").read_bytes()
    assert a == b
    assert generate(SampleSpec(seed=8)).iloc[-1]["close"] != generate(SampleSpec()).iloc[-1]["close"]


def test_committed_sample_matches_the_generator(tmp_path: Path) -> None:
    folder = Path(__file__).resolve().parents[2] / "data" / "sample"
    dirty = write_dirty_sample(write_sample(SampleSpec(), tmp_path), tmp_path)
    for name in ("SYNTH-A_1d.csv", dirty.name, dirty.with_suffix(".injected.json").name):
        assert (folder / name).read_bytes() == (tmp_path / name).read_bytes(), name


def test_every_injected_defect_is_detected(tmp_path: Path) -> None:
    dirty = write_dirty_sample(write_sample(SampleSpec(), tmp_path), tmp_path)
    injected = json.loads(dirty.with_suffix(".injected.json").read_text())
    r = read_bars(dirty.read_bytes(), source_timezone="America/New_York", timeframe="1d")
    rules = {i.rule for i in r.issues}
    expected = {i["kind"] for i in injected} - {"missing_interval"}
    expected = {"non_positive_price" if k == "non_positive_price" else k for k in expected}
    assert expected <= rules, expected - rules
    assert rules <= expected, rules - expected  # nothing flagged that was not injected
    # Missing interval: three weekdays dropped -> one gap of 3; every rejected bar leaves a 1-bar gap.
    assert sorted(g.missing_bars for g in r.gaps) == [1] * 8 + [3]
    assert r.summary()["rejected"] == 10


def test_naive_times_use_the_declared_zone_and_dst() -> None:
    r = read_bars(
        csv("2024-03-08 09:30:00,10,11,9,10,100", "2024-03-11 09:30:00,10,11,9,10,100"),
        source_timezone="America/New_York",
        timeframe="1d",
    )
    assert [t.isoformat() for t in r.bars.index] == ["2024-03-08T14:30:00+00:00", "2024-03-11T13:30:00+00:00"]
    assert r.gaps == []  # weekend, and the DST change does not count as a gap
    assert "America/New_York" in r.meta["timezone_conversion"]


def test_offsets_are_respected() -> None:
    r = read_bars(csv("2024-03-08T09:30:00+05:30,10,11,9,10,1"), source_timezone="UTC", timeframe="1d")
    assert r.bars.index[0].isoformat() == "2024-03-08T04:00:00+00:00"
    assert "offsets" in r.meta["timezone_conversion"]


def test_nonexistent_and_ambiguous_local_times_are_rejected() -> None:
    r = read_bars(
        csv("2024-03-10 01:00:00,10,11,9,10,1", "2024-03-10 02:30:00,10,11,9,10,1", "2024-11-03 01:30:00,10,11,9,10,1"),
        source_timezone="America/New_York",
        timeframe="1h",
    )
    bad = [i for i in r.issues if i.rule == "invalid_timestamp"]
    assert len(bad) == 2 and all("DST" in i.detail for i in bad)
    assert len(r.bars) == 1


def test_hourly_gap_audit() -> None:
    idx = pd.DatetimeIndex(["2024-01-01 00:00", "2024-01-01 01:00", "2024-01-01 05:00"], tz="UTC")
    gaps = gap_audit(idx, "1h", "UTC")
    assert len(gaps) == 1 and gaps[0].missing_bars == 3


def test_ohlc_rules() -> None:
    r = read_bars(
        csv(
            "2024-01-01,10,9,11,10,1",  # high < low
            "2024-01-02,10,12,9,13,1",  # close > high
            "2024-01-03,10,12,9,11,0",  # zero volume: kept
            "2024-01-04,10,12,9,11,-1",  # negative volume
            "2024-01-05,0,12,9,11,1",  # zero price
            "2024-01-08,abc,12,9,11,1",  # not a number
            "2024-01-09,10,12,9,inf,1",  # infinite
        ),
        source_timezone="UTC",
        timeframe="1d",
    )
    rules = sorted(i.rule for i in r.issues)
    assert rules == [
        "impossible_ohlc",
        "impossible_ohlc",
        "invalid_number",
        "negative_volume",
        "non_finite",
        "non_positive_price",
        "zero_volume",
    ]
    assert len(r.bars) == 1


def test_duplicates_and_order() -> None:
    r = read_bars(
        csv(
            "2024-01-03,10,11,9,10,1",
            "2024-01-02,10,11,9,10,1",
            "2024-01-02,10,11,9,10,1",
            "2024-01-04,10,11,9,10,1",
            "2024-01-04,10,11,9,10,2",
        ),
        source_timezone="UTC",
        timeframe="1d",
    )
    assert sorted(i.rule for i in r.issues) == ["conflicting_duplicate", "conflicting_duplicate", "duplicate_bar", "not_sorted"]
    assert list(r.bars.index.strftime("%Y-%m-%d")) == ["2024-01-02", "2024-01-03"]


def test_file_level_rejections() -> None:
    with pytest.raises(ImportRejected, match="missing columns"):
        read_bars(b"time,open\n1,2\n", source_timezone="UTC", timeframe="1d")
    with pytest.raises(ImportRejected, match="unknown time zone"):
        read_bars(csv("2024-01-01,1,1,1,1,1"), source_timezone="Mars/Olympus", timeframe="1d")
    with pytest.raises(ImportRejected, match="exceeds"):
        read_bars(csv(*["2024-01-01,1,1,1,1,1"] * 5), source_timezone="UTC", timeframe="1d", max_rows=4)
    with pytest.raises(ImportRejected, match="timeframe"):
        read_bars(csv("2024-01-01,1,1,1,1,1"), source_timezone="UTC", timeframe="5m")
