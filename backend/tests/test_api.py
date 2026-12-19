"""API: import, quality, backtests, traceable metrics, research, reports, input limits."""

from __future__ import annotations

import math

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from finrisk import metrics as m
from finrisk.config import get_settings


def test_import_sample_and_quality(client: TestClient) -> None:
    r = client.post("/api/v1/data/import-sample", json={"which": "dirty"})
    assert r.status_code == 200
    body = r.json()
    assert body["rejected"] == 10 and body["gaps"] == 9 and body["already_loaded"] is False
    again = client.post("/api/v1/data/import-sample", json={"which": "dirty"}).json()
    assert again["already_loaded"] is True and again["source_id"] == body["source_id"]
    q = client.get("/api/v1/data/quality", params={"source_id": body["source_id"]}).json()
    assert q["summary"]["missing_bars"] == 11
    assert {i["rule"] for i in q["issues"]} >= {"impossible_ohlc", "conflicting_duplicate", "invalid_timestamp"}
    assert any(g["missing_bars"] == 3 for g in q["gaps"])
    src = client.get("/api/v1/data/sources").json()[0]
    assert src["source_timezone"] == "America/New_York" and "converted to UTC" in src["timezone_conversion"]
    assert src["is_current"] is True


def test_upload_limits_and_validation(client: TestClient) -> None:
    ok = "timestamp,open,high,low,close,volume\n2024-01-02,10,11,9,10,5\n2024-01-03,10,11,9,10.5,5\n"
    r = client.post(
        "/api/v1/data/import",
        data={"symbol": "test1", "timeframe": "1d", "source_timezone": "UTC"},
        files={"file": ("../../x.csv", ok)},
    )
    assert r.status_code == 200, r.text
    assert client.get("/api/v1/data/sources").json()[0]["file_name"] == "x.csv"  # path stripped
    bad_symbol = client.post(
        "/api/v1/data/import",
        data={"symbol": "../etc", "timeframe": "1d", "source_timezone": "UTC"},
        files={"file": ("a.csv", ok)},
    )
    assert bad_symbol.status_code == 422
    not_csv = client.post(
        "/api/v1/data/import", data={"symbol": "A", "timeframe": "1d", "source_timezone": "UTC"}, files={"file": ("a.exe", ok)}
    )
    assert not_csv.status_code == 422
    bad_zone = client.post(
        "/api/v1/data/import",
        data={"symbol": "A", "timeframe": "1d", "source_timezone": "Nowhere/X"},
        files={"file": ("a.csv", ok)},
    )
    assert bad_zone.status_code == 422 and "time zone" in bad_zone.json()["detail"]
    s = get_settings()
    limit = s.max_upload_bytes
    s.max_upload_bytes = 50
    try:
        big = client.post(
            "/api/v1/data/import",
            data={"symbol": "A", "timeframe": "1d", "source_timezone": "UTC"},
            files={"file": ("a.csv", ok)},
        )
        assert big.status_code == 413
    finally:
        s.max_upload_bytes = limit


def test_backtest_endpoints_and_assumptions_are_stored(client: TestClient, run_id: int) -> None:
    run = client.get(f"/api/v1/backtests/{run_id}").json()
    assert run["assumptions"]["stop_loss_pct"] == 0.1
    assert run["assumptions"]["execution"].startswith("signal at close")
    assert run["assumptions"]["mode"].startswith("research only")
    assert len(run["bars_sha256"]) == 64 and run["processing_version"] == "1"
    assert run["metrics"]["strategy"]["trade_count"]["value"] > 0
    assert client.get("/api/v1/backtests").json()[0]["run_id"] == run_id
    assert client.get("/api/v1/backtests/9999").status_code == 404


def test_metrics_are_traceable_to_persisted_trades_and_equity(client: TestClient, run_id: int) -> None:
    met = client.get(f"/api/v1/metrics/{run_id}").json()["strategy"]
    trades = pd.DataFrame(client.get(f"/api/v1/trades/{run_id}").json())
    eq = pd.DataFrame(client.get(f"/api/v1/equity-curve/{run_id}").json())
    eq.index = pd.to_datetime(eq["ts"], utc=True)
    assert met["trade_count"]["value"] == len(trades)
    assert met["win_rate"]["value"] == pytest.approx((trades["net_pnl"] > 0).mean())
    assert met["expectancy"]["value"] == pytest.approx(trades["net_pnl"].mean())
    assert met["total_costs"]["value"] == pytest.approx((trades["commission"] + trades["spread_cost"] + trades["slippage_cost"]).sum())
    curve = m.curve_metrics(eq["equity"], 100_000, 252)
    for key in ("total_return", "max_drawdown", "sharpe", "volatility"):
        assert met[key]["value"] == pytest.approx(curve[key])
    assert met["exposure"]["value"] == pytest.approx((eq["position"] > 0).mean())
    # Every trade's P&L reconciles with its fills and costs.
    for t in trades.itertuples():
        assert t.net_pnl == pytest.approx(t.quantity * (t.exit_price - t.entry_price) - t.commission)
    assert eq["equity"].iloc[-1] == pytest.approx(100_000 + trades["net_pnl"].sum())


def test_backtest_validation(client: TestClient) -> None:
    client.post("/api/v1/data/import-sample", json={"which": "clean"})
    assert client.post("/api/v1/backtests", json={"symbol": "SYNTH-A", "strategy": "martingale"}).status_code == 422
    r = client.post("/api/v1/backtests", json={"symbol": "SYNTH-A", "strategy": "sma_cross", "params": {"fast": 50, "slow": 20}})
    assert r.status_code == 422 and "fast" in r.json()["detail"]
    r = client.post("/api/v1/backtests", json={"symbol": "SYNTH-A", "strategy": "sma_cross", "assumptions": {"sizing": "risk_per_trade"}})
    assert r.status_code == 422
    assert client.post("/api/v1/backtests", json={"symbol": "NOPE", "strategy": "sma_cross"}).status_code == 404
    windowed = client.post(
        "/api/v1/backtests", json={"symbol": "SYNTH-A", "strategy": "breakout", "start": "2020-01-01", "end": "2021-12-31"}
    )
    assert windowed.status_code == 201
    run = client.get(f"/api/v1/backtests/{windowed.json()['run_id']}").json()
    assert run["period_start"].startswith("2020-01-01") and run["period_end"].startswith("2021-12-31")


def test_research_report_and_download(client: TestClient, run_id: int) -> None:
    r = client.post(f"/api/v1/research/{run_id}", json={"space": {"fast": [10, 20], "slow": [100, 150]}, "bootstrap_samples": 200})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["split"]["trials"] == 4 and len(body["walk_forward"]["folds"]) >= 3
    assert client.get(f"/api/v1/research/{run_id}").json()["research_id"] == body["research_id"]
    too_big = client.post(f"/api/v1/research/{run_id}", json={"space": {"fast": list(range(1, 12)), "slow": list(range(100, 107))}})
    assert too_big.status_code == 422
    rep = client.post(f"/api/v1/reports/{run_id}").json()
    md = client.get(f"/api/v1/reports/{rep['markdown']['report_id']}/download")
    assert md.status_code == 200 and "attachment" in md.headers["content-disposition"]
    text = md.text
    assert "not financial advice" in text and "Order timing" in text and "Research checks" in text
    html = client.get(f"/api/v1/reports/{rep['html']['report_id']}/download")
    assert html.headers["content-security-policy"].startswith("default-src 'none'")
    assert "<script" not in html.text
    # Deterministic: same stored rows give the same report bytes.
    again = client.post(f"/api/v1/reports/{run_id}").json()
    assert again["markdown"]["sha256"] == rep["markdown"]["sha256"]


def test_meta_endpoints(client: TestClient) -> None:
    assert client.get("/api/v1/health").json()["status"] == "ok"
    s = client.get("/api/v1/settings").json()
    assert s["llm_provider"] == "none" and "no broker" in s["trading"]
    assert {i["key"] for i in client.get("/api/v1/indicators").json()} >= {"sma", "ema", "rsi", "atr"}
    assert all(not math.isnan(len(x["description"])) for x in client.get("/api/v1/strategies").json())


def test_read_only_demo_refuses_uploads_but_keeps_samples(client: TestClient) -> None:
    s = get_settings()
    s.demo_read_only = True
    try:
        assert client.get("/api/v1/settings").json()["uploads_enabled"] is False
        ok = "timestamp,open,high,low,close,volume\n2024-01-02,10,11,9,10,5\n2024-01-03,10,11,9,10.5,5\n"
        r = client.post(
            "/api/v1/data/import",
            data={"symbol": "A", "timeframe": "1d", "source_timezone": "UTC"},
            files={"file": ("a.csv", ok)},
        )
        assert r.status_code == 403 and "turned off" in r.json()["detail"]
        assert client.get("/api/v1/data/sources").json() == []
        assert client.post("/api/v1/data/import-sample", json={"which": "clean"}).status_code == 200
    finally:
        s.demo_read_only = False
    assert client.get("/api/v1/settings").json()["uploads_enabled"] is True


def test_writes_are_rate_limited_per_client(client: TestClient) -> None:
    s = get_settings()
    limit = s.write_rate_limit_per_minute
    s.write_rate_limit_per_minute = 3
    try:
        codes = [client.post("/api/v1/data/import-sample", json={"which": "clean"}).status_code for _ in range(4)]
        assert codes == [200, 200, 200, 429]
        blocked = client.post("/api/v1/backtests", json={})
        assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) >= 1
        assert client.get("/api/v1/data/sources").status_code == 200  # reads are never limited
    finally:
        s.write_rate_limit_per_minute = limit


def test_write_limiter_window_slides() -> None:
    from finrisk.api import WriteLimiter

    lim = WriteLimiter()
    assert [lim.hit("ip", 2, now=t) for t in (0.0, 1.0)] == [0, 0]
    assert lim.hit("ip", 2, now=2.0) > 0
    assert lim.hit("other", 2, now=2.0) == 0  # keyed per client
    assert lim.hit("ip", 2, now=60.5) == 0  # first hit left the window


def test_client_address_ignores_forged_forwarded_entries() -> None:
    from starlette.requests import Request

    from finrisk.client_ip import UNRESOLVED, client_ip

    def req(*xff: str) -> Request:
        headers = [(b"x-forwarded-for", v.encode()) for v in xff]
        return Request({"type": "http", "headers": headers, "client": ("10.0.0.9", 1)})

    proxy = "198.51.100.1"
    assert client_ip(req("203.0.113.7"), 0) == "10.0.0.9"
    assert client_ip(req(f"1.1.1.1, 203.0.113.7, {proxy}"), 2) == "203.0.113.7"
    assert client_ip(req("1.1.1.1", f"203.0.113.7, {proxy}"), 2) == "203.0.113.7"
    assert client_ip(req(f"garbage, {proxy}"), 2) == UNRESOLVED
    assert client_ip(req(proxy), 2) == UNRESOLVED


def test_forged_forwarded_headers_do_not_reset_the_write_limit(client: TestClient) -> None:
    """F-14: a new X-Forwarded-For value per request must not give the client a fresh bucket."""
    s = get_settings()
    limit, hops = s.write_rate_limit_per_minute, s.trusted_proxy_hops
    s.write_rate_limit_per_minute, s.trusted_proxy_hops = 3, 2
    try:
        codes = [
            client.post(
                "/api/v1/data/import-sample",
                json={"which": "clean"},
                headers={"X-Forwarded-For": f"10.0.{i}.1, 203.0.113.7, 198.51.100.1"},
            ).status_code
            for i in range(5)
        ]
        assert codes == [200, 200, 200, 429, 429]
        other = client.post(
            "/api/v1/data/import-sample",
            json={"which": "clean"},
            headers={"X-Forwarded-For": "203.0.113.8, 198.51.100.1"},
        )
        assert other.status_code == 200  # a different real client keeps its own limit
        s.trusted_proxy_hops = 0  # with no trusted proxy the header is ignored entirely
        plain = [
            client.post("/api/v1/data/import-sample", json={"which": "clean"}, headers={"X-Forwarded-For": f"9.9.9.{i}"}).status_code
            for i in range(4)
        ]
        assert plain == [200, 200, 200, 429]
    finally:
        s.write_rate_limit_per_minute, s.trusted_proxy_hops = limit, hops
