"""Guard rails: no broker, order or credential code anywhere in the package or the API."""

from __future__ import annotations

import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "finrisk"
FORBIDDEN = re.compile(
    r"\b(ccxt|alpaca|ib_insync|ibapi|oandapyV20|binance|kiteconnect|MetaTrader5|place_order|submit_order|create_order|api_secret)\b",
    re.IGNORECASE,
)


def test_no_broker_or_order_code() -> None:
    hits = [
        f"{p.name}:{n}"
        for p in PACKAGE.rglob("*.py")
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if FORBIDDEN.search(line)
    ]
    assert hits == []


def test_api_has_no_order_or_credential_routes() -> None:
    from finrisk.api import app

    paths = {getattr(r, "path", "") for r in app.routes}
    assert not [p for p in paths if re.search(r"order|broker|account|credential|trade/execute|live", p)]


def test_network_access_is_limited_to_the_optional_llm_adapter() -> None:
    users = [
        p.name
        for p in PACKAGE.rglob("*.py")
        if re.search(r"^\s*(import|from)\s+(requests|httpx|urllib|socket|anthropic)\b", p.read_text(encoding="utf-8"), re.M)
    ]
    assert users == ["assistant.py"]
