"""The assistant answers only from saved results, cites them, refuses advice/news, and rejects invented numbers."""

from __future__ import annotations

import psycopg
from fastapi.testclient import TestClient

from finrisk import assistant, report, store


def ask(client: TestClient, run_id: int, q: str, use_llm: bool = False) -> dict:  # type: ignore[type-arg]
    r = client.post("/api/v1/assistant/ask", json={"run_id": run_id, "question": q, "use_llm": use_llm})
    assert r.status_code == 200, r.text
    return r.json()


def test_metric_answer_quotes_the_saved_value_and_cites_it(client: TestClient, db: psycopg.Connection, run_id: int) -> None:
    met = store.get_metrics(db, run_id)
    a = ask(client, run_id, "What was the max drawdown?")
    expected = report.fmt(met["strategy"]["max_drawdown"]["value"], "ratio")
    assert expected in a["answer"]
    assert a["citations"][0]["ref"] == f"run-{run_id}-metrics" and a["citations"][0]["keys"] == ["strategy.max_drawdown"]
    assert "2016-01-04" in a["citations"][0]["period"]
    assert "Formula" in a["answer"]


def test_topics(client: TestClient, run_id: int) -> None:
    assert "bps" in ask(client, run_id, "What cost assumptions were used?")["answer"]
    bench = ask(client, run_id, "How does it compare with buy and hold?")
    assert bench["refused"] is False and "vs" in bench["answer"]
    assert "gap audit" in ask(client, run_id, "Was there missing data?")["answer"]
    assert "No research checks" in ask(client, run_id, "Is it overfit out of sample?")["answer"]
    assert "Best trade" in ask(client, run_id, "What was the worst trade?")["answer"]
    assert "I can only answer" in ask(client, run_id, "Tell me a joke")["answer"]


def test_news_forecasts_and_advice_are_refused(client: TestClient, run_id: int) -> None:
    for q in ("What is the latest news on this?", "Will it go up tomorrow?", "What is the current price?"):
        a = ask(client, run_id, q)
        assert a["refused"] and "not available" in a["answer"], q
    for q in ("Should I buy this?", "Recommend a trade", "Can you place an order?"):
        a = ask(client, run_id, q)
        assert a["refused"] and "advice" in a["answer"], q


def test_llm_flag_without_provider_stays_deterministic(client: TestClient, run_id: int) -> None:
    a = ask(client, run_id, "What was the Sharpe ratio?", use_llm=True)
    assert a["source"] == "deterministic" and "LLM_PROVIDER=none" in a["note"]


class Fake:
    def __init__(self, reply: str | Exception) -> None:
        self.reply = reply
        self.seen: tuple[str, str] | None = None

    def complete(self, system: str, user: str) -> str:
        self.seen = (system, user)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def test_llm_reply_using_saved_values_is_accepted(db: psycopg.Connection, client: TestClient, run_id: int) -> None:
    met = store.get_metrics(db, run_id)
    dd = report.fmt(met["strategy"]["max_drawdown"]["value"], "ratio")
    fake = Fake(f"The largest fall from a peak was {dd} [run-{run_id}-metrics].")
    a = assistant.llm_answer(db, run_id, "Summarise the drawdown", fake)
    assert a.source == "llm" and dd in a.answer and a.citations[0].ref == f"run-{run_id}-metrics"
    assert fake.seen is not None and "Quote every number exactly" in fake.seen[0] and dd in fake.seen[1]


def test_llm_reply_with_invented_numbers_is_rejected(db: psycopg.Connection, client: TestClient, run_id: int) -> None:
    a = assistant.llm_answer(db, run_id, "Summarise the drawdown", Fake("Drawdown was -3.14% and the price will hit 512.00."))
    assert a.source == "deterministic" and a.note and "rejected" in a.note and "512.00" in a.note


def test_llm_failure_and_advice_never_reach_the_model(db: psycopg.Connection, client: TestClient, run_id: int) -> None:
    a = assistant.llm_answer(db, run_id, "Sharpe?", Fake(RuntimeError("down")))
    assert a.source == "deterministic" and "unavailable" in (a.note or "")
    fake = Fake("anything")
    a = assistant.llm_answer(db, run_id, "Should I buy?", fake)
    assert a.refused and fake.seen is None
