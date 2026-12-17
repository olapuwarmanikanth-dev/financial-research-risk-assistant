"""DB tests run against TEST_DATABASE_URL, whose research schema is dropped and recreated.
Never point it at a database you care about."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from finrisk import store
from finrisk.config import get_settings
from finrisk.db import connect, reset
from finrisk.generate import SampleSpec, write_dirty_sample, write_sample


@pytest.fixture(scope="session")
def db_url() -> str:
    url = get_settings().test_database_url
    if not url:
        pytest.skip("TEST_DATABASE_URL not configured")
    assert url.rsplit("/", 1)[-1].split("?")[0].endswith("_test"), "refusing to run against a non-test database"
    return url


@pytest.fixture
def db(db_url: str) -> Iterator[psycopg.Connection]:
    with connect(db_url) as conn:
        reset(conn)
        store.seed_reference_data(conn)
        yield conn


@pytest.fixture(scope="session")
def sample_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("sample")
    write_dirty_sample(write_sample(SampleSpec(), folder), folder)
    return folder


@pytest.fixture
def client(db: psycopg.Connection, sample_dir: Path) -> Iterator[TestClient]:
    from finrisk.api import app, get_conn, write_limiter

    write_limiter.reset()

    db.autocommit = True
    settings = get_settings()
    original = settings.sample_dir
    settings.sample_dir = sample_dir

    def override() -> Iterator[psycopg.Connection]:
        yield db

    app.dependency_overrides[get_conn] = override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    settings.sample_dir = original


@pytest.fixture
def run_id(client: TestClient) -> int:
    assert client.post("/api/v1/data/import-sample", json={"which": "clean"}).status_code == 200
    r = client.post(
        "/api/v1/backtests",
        json={
            "symbol": "SYNTH-A",
            "strategy": "sma_cross",
            "params": {"fast": 20, "slow": 100},
            "assumptions": {"stop_loss_pct": 0.1},
        },
    )
    assert r.status_code == 201, r.text
    return int(r.json()["run_id"])
