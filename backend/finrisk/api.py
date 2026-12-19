"""Research API. Read-only with respect to markets: there is no broker, order or credential endpoint."""

from __future__ import annotations

import re
import threading
import time
from collections import deque
from collections.abc import Iterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any, Literal

import pandas as pd
import psycopg
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field, field_validator

from finrisk import __version__, assistant, report, research, store
from finrisk import backtest as bt
from finrisk import indicators as ind
from finrisk.bars import TIMEFRAMES, ImportRejected, read_bars
from finrisk.client_ip import client_ip
from finrisk.config import get_settings
from finrisk.db import to_psycopg_url

SYMBOL = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,19}$")
MAX_GRID = 60

_pool: ConnectionPool | None = None


def get_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        url = get_settings().database_url
        if not url:
            raise RuntimeError("DATABASE_URL is not set")
        _pool = ConnectionPool(to_psycopg_url(url), min_size=1, max_size=5, open=True, kwargs={"options": "-c TimeZone=UTC"})
    return _pool


def get_conn() -> Iterator[psycopg.Connection]:
    with get_pool().connection() as conn:
        yield conn


Conn = Annotated[psycopg.Connection, Depends(get_conn)]


@asynccontextmanager
async def lifespan(_: FastAPI):  # type: ignore[no-untyped-def]
    yield
    if _pool is not None:
        _pool.close()


app = FastAPI(title="Financial research and risk API (educational, read-only)", version=__version__, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


class WriteLimiter:
    """Sliding one-minute window per client key. In memory: fine for the single free-plan instance."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, per_minute: int, now: float | None = None) -> int:
        """Record a request; return 0 if allowed, else the seconds to wait."""
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] >= 60:
                q.popleft()
            if len(q) >= per_minute:
                return max(1, int(60 - (now - q[0])) + 1)
            q.append(now)
            if len(self._hits) > 10_000:  # bound memory under many distinct clients
                self._hits = {k: v for k, v in self._hits.items() if v and now - v[-1] < 60}
            return 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


write_limiter = WriteLimiter()
UPLOAD_PATH = "/api/v1/data/import"


@app.middleware("http")
async def protect_writes(request: Request, call_next: Any) -> Any:
    if request.method == "POST" and request.url.path.startswith("/api/"):
        s = get_settings()
        if s.demo_read_only and request.url.path == UPLOAD_PATH:
            return JSONResponse(
                status_code=403,
                content={"detail": "Uploads are turned off on this public demo. Run the project locally to import your own data."},
            )
        if s.write_rate_limit_per_minute > 0:
            key = client_ip(request, s.trusted_proxy_hops)
            wait = write_limiter.hit(key, s.write_rate_limit_per_minute)
            if wait:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Too many requests. Please wait a moment and try again."},
                    headers={"Retry-After": str(wait)},
                )
    return await call_next(request)


@app.exception_handler(LookupError)
def not_found(_: Any, exc: LookupError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc).strip("'")})


@app.exception_handler(ImportRejected)
def rejected(_: Any, exc: ImportRejected) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


# ---------------------------------------------------------------- meta


@app.get("/api/v1/health")
def health(conn: Conn) -> dict[str, Any]:
    conn.execute("SELECT 1")
    return {"status": "ok", "version": __version__}


@app.get("/api/v1/settings")
def settings_info() -> dict[str, Any]:
    s = get_settings()
    return {
        "llm_provider": s.llm_provider,
        "max_upload_bytes": s.max_upload_bytes,
        "max_upload_rows": s.max_upload_rows,
        "uploads_enabled": not s.demo_read_only,
        "risk_notice": report.RISK_NOTICE,
        "trading": "none: no broker connection, no order placement, no credential storage",
    }


@app.get("/api/v1/indicators")
def indicators() -> list[dict[str, Any]]:
    return [{"key": k, "name": s.name, "formula": s.formula, "params": s.params} for k, s in ind.REGISTRY.items()]


@app.get("/api/v1/strategies")
def strategies() -> list[dict[str, Any]]:
    return [{"key": k, "params": d, "description": desc} for k, (_, d, desc) in bt.STRATEGIES.items()]


# ---------------------------------------------------------------- data


def _import(
    conn: psycopg.Connection, data: bytes, symbol: str, timeframe: str, tz: str, name: str, synthetic: bool, license_note: str
) -> dict[str, Any]:
    s = get_settings()
    if not SYMBOL.match(symbol):
        raise HTTPException(422, "symbol must be 1-20 characters: A-Z, 0-9, '.', '_' or '-'")
    if timeframe not in TIMEFRAMES:
        raise HTTPException(422, f"timeframe must be one of {sorted(TIMEFRAMES)}")
    result = read_bars(data, source_timezone=tz, timeframe=timeframe, max_rows=s.max_upload_rows)
    if len(result.bars) < 2:
        raise HTTPException(422, "fewer than 2 valid bars after validation")
    return store.save_import(conn, result, symbol=symbol, file_name=name, file_bytes=data, synthetic=synthetic, license_note=license_note)


@app.post("/api/v1/data/import")
async def import_file(
    conn: Conn,
    file: Annotated[UploadFile, File()],
    symbol: Annotated[str, Form()],
    timeframe: Annotated[str, Form()],
    source_timezone: Annotated[str, Form()],
    license_note: Annotated[str, Form(max_length=300)] = "Provided by the user; licence not verified by this tool.",
) -> dict[str, Any]:
    limit = get_settings().max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"file larger than {limit} bytes")
    name = Path(file.filename or "upload.csv").name[:200]
    if not name.lower().endswith(".csv"):
        raise HTTPException(422, "only .csv files are accepted")
    return _import(conn, data, symbol.upper(), timeframe, source_timezone, name, False, license_note)


class SampleRequest(BaseModel):
    which: Literal["clean", "dirty"] = "clean"


@app.post("/api/v1/data/import-sample")
def import_sample(conn: Conn, req: SampleRequest) -> dict[str, Any]:
    folder = get_settings().sample_dir
    symbol = "SYNTH-A" if req.which == "clean" else "SYNTH-DIRTY"
    path = folder / f"{symbol}_1d.csv"
    if not path.exists():
        raise HTTPException(404, f"sample file missing: run `finrisk generate` ({path.name})")
    return _import(conn, path.read_bytes(), symbol, "1d", "America/New_York", path.name, True, store.SYNTHETIC_LICENSE)


@app.get("/api/v1/data/sources")
def sources(conn: Conn) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "SELECT d.source_id, i.symbol, i.is_synthetic, i.license_note, d.file_name, d.file_sha256, d.timeframe, "
            "d.source_timezone, d.timezone_conversion, d.rows_read, d.bars_loaded, d.first_bar, d.last_bar, d.processing_version, "
            "d.imported_at, (SELECT max(quality_run_id) FROM research.data_quality_runs q WHERE q.source_id = d.source_id) "
            "AS quality_run_id, EXISTS (SELECT 1 FROM research.bars b WHERE b.source_id = d.source_id) AS is_current "
            "FROM research.data_sources d JOIN research.instruments i USING (instrument_id) ORDER BY d.source_id DESC"
        ).fetchall()


@app.get("/api/v1/data/quality")
def quality(conn: Conn, source_id: int | None = None) -> dict[str, Any]:
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(
            "SELECT q.quality_run_id, q.source_id, q.created_at, q.processing_version, q.summary, q.issues, q.gaps, "
            "d.file_name, i.symbol FROM research.data_quality_runs q JOIN research.data_sources d USING (source_id) "
            "JOIN research.instruments i USING (instrument_id) "
            "WHERE %(sid)s::int IS NULL OR q.source_id = %(sid)s ORDER BY q.quality_run_id DESC LIMIT 1",
            {"sid": source_id},
        ).fetchone()
    if row is None:
        raise LookupError("no data has been imported yet")
    return row


@app.get("/api/v1/data/bars")
def bars(conn: Conn, symbol: str, timeframe: str = "1d") -> dict[str, Any]:
    df, source_id = store.load_bars(conn, symbol, timeframe)
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "source_id": source_id,
        "points": [{"ts": ts.isoformat(), "close": c, "volume": v} for ts, c, v in zip(df.index, df["close"], df["volume"], strict=True)],
    }


# ---------------------------------------------------------------- backtests


class AssumptionsIn(BaseModel):
    initial_capital: float = Field(100_000, gt=0, le=1e9)
    commission_bps: float = Field(1.0, ge=0, le=100)
    spread_bps: float = Field(5.0, ge=0, le=500)
    slippage_bps: float = Field(2.0, ge=0, le=500)
    sizing: Literal["fixed_fraction", "risk_per_trade"] = "fixed_fraction"
    fraction: float = Field(1.0, gt=0, le=2)
    risk_per_trade: float = Field(0.01, gt=0, le=0.1)
    max_leverage: float = Field(1.0, gt=0, le=2)
    stop_loss_pct: float | None = Field(None, gt=0, lt=1)
    take_profit_pct: float | None = Field(None, gt=0, lt=10)


class BacktestIn(BaseModel):
    symbol: str
    timeframe: str = "1d"
    strategy: str
    params: dict[str, float | int] = {}
    assumptions: AssumptionsIn = AssumptionsIn()
    start: str | None = None  # ISO date, UTC; bars before it only warm up indicators
    end: str | None = None

    @field_validator("strategy")
    @classmethod
    def known(cls, v: str) -> str:
        if v not in bt.STRATEGIES:
            raise ValueError(f"strategy must be one of {sorted(bt.STRATEGIES)}")
        return v


def _assumptions(a: AssumptionsIn, timeframe: str) -> bt.Assumptions:
    ppy = 252 if timeframe == "1d" else 24 * 365
    out = bt.Assumptions(**a.model_dump(), periods_per_year=ppy)
    try:
        out.validate()
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return out


def _ts(value: str | None, end: bool = False) -> pd.Timestamp | None:
    if not value:
        return None
    try:
        t = pd.Timestamp(value)
    except ValueError as exc:
        raise HTTPException(422, f"bad date {value!r}") from exc
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    return t + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1) if end and len(value) <= 10 else t


@app.post("/api/v1/backtests", status_code=201)
def create_backtest(conn: Conn, req: BacktestIn) -> dict[str, Any]:
    a = _assumptions(req.assumptions, req.timeframe)
    df, source_id = store.load_bars(conn, req.symbol, req.timeframe)
    params = {k: (int(v) if float(v).is_integer() else v) for k, v in req.params.items()}
    try:
        sig = bt.signals_for(df, req.strategy, params)
        result = bt.run(df, sig, a, start=_ts(req.start), end=_ts(req.end, end=True))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    used = df.loc[: result.equity.index[-1]]
    run_id = store.save_run(
        conn,
        symbol=req.symbol,
        timeframe=req.timeframe,
        strategy=req.strategy,
        params=params,
        assumptions=a,
        result=result,
        source_id=source_id,
        bars_sha256=store.bars_digest(used),
    )
    return {"run_id": run_id}


@app.get("/api/v1/backtests")
def list_backtests(conn: Conn) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "SELECT r.run_id, i.symbol, r.timeframe, s.strategy, s.params, r.period_start, r.period_end, r.created_at, "
            "(SELECT value FROM research.metrics m WHERE m.run_id = r.run_id AND scope = 'strategy' "
            "AND key = 'total_return') AS total_return, "
            "(SELECT value FROM research.metrics m WHERE m.run_id = r.run_id AND scope = 'strategy' "
            "AND key = 'max_drawdown') AS max_drawdown, "
            "jsonb_array_length(r.warnings) AS warning_count "
            "FROM research.backtest_runs r JOIN research.instruments i USING (instrument_id) "
            "JOIN research.strategy_configs s USING (strategy_config_id) ORDER BY r.run_id DESC LIMIT 200"
        ).fetchall()


@app.get("/api/v1/backtests/{run_id}")
def get_backtest(conn: Conn, run_id: int) -> dict[str, Any]:
    run = store.get_run(conn, run_id)
    if run is None:
        raise LookupError(f"run {run_id} not found")
    return {**run, "metrics": store.get_metrics(conn, run_id)}


@app.get("/api/v1/metrics/{run_id}")
def metrics(conn: Conn, run_id: int) -> dict[str, Any]:
    if store.get_run(conn, run_id) is None:
        raise LookupError(f"run {run_id} not found")
    return store.get_metrics(conn, run_id)


@app.get("/api/v1/equity-curve/{run_id}")
def equity_curve(conn: Conn, run_id: int) -> list[dict[str, Any]]:
    if store.get_run(conn, run_id) is None:
        raise LookupError(f"run {run_id} not found")
    return store.get_equity(conn, run_id)


@app.get("/api/v1/trades/{run_id}")
def trades(conn: Conn, run_id: int) -> list[dict[str, Any]]:
    if store.get_run(conn, run_id) is None:
        raise LookupError(f"run {run_id} not found")
    return store.get_trades(conn, run_id)


# ---------------------------------------------------------------- research checks


class ResearchIn(BaseModel):
    space: dict[str, list[float | int]]
    train: float = Field(0.6, gt=0.2, lt=0.9)
    validation: float = Field(0.2, gt=0.05, lt=0.5)
    walk_forward_train_bars: int = Field(756, ge=50, le=5000)
    walk_forward_test_bars: int = Field(252, ge=20, le=2000)
    bootstrap_samples: int = Field(2000, ge=100, le=10_000)


@app.post("/api/v1/research/{run_id}", status_code=201)
def run_research(conn: Conn, run_id: int, req: ResearchIn) -> dict[str, Any]:
    run = store.get_run(conn, run_id)
    if run is None:
        raise LookupError(f"run {run_id} not found")
    _, defaults, _ = bt.STRATEGIES[run["strategy"]]
    if set(req.space) - set(defaults) or not req.space:
        raise HTTPException(422, f"search space keys must be among {sorted(defaults)}")
    space = {k: [int(v) if float(v).is_integer() else v for v in vals] for k, vals in req.space.items()}
    if len(research.grid(space)) > MAX_GRID:
        raise HTTPException(422, f"search space has more than {MAX_GRID} combinations")
    a = bt.Assumptions(**{k: v for k, v in run["assumptions"].items() if k in bt.Assumptions.__dataclass_fields__})
    df, _ = store.load_bars(conn, run["symbol"], run["timeframe"])
    df = df.loc[run["period_start"] : run["period_end"]]
    params = run["params"]
    try:
        split = research.split_test(df, run["strategy"], space, a, req.train, req.validation)
        wf = research.walk_forward(df, run["strategy"], space, a, req.walk_forward_train_bars, req.walk_forward_test_bars)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    result = {
        "split": {k: v for k, v in split.items() if k != "all_trials"},
        "trials_table": [
            {"params": t["params"], "train_sharpe": t["train"]["sharpe"], "validation_sharpe": t["validation"]["sharpe"]}
            for t in split["all_trials"]
        ],
        "walk_forward": wf,
        "cost_sensitivity": research.cost_sensitivity(df, run["strategy"], params, a),
        "parameter_sensitivity": research.parameter_sensitivity(df, run["strategy"], space, a),
        "bootstrap": research.bootstrap_trades([t["return_pct"] for t in store.get_trades(conn, run_id)], req.bootstrap_samples),
    }
    research_id = store.save_research(conn, run_id, req.model_dump(), result)
    return {"research_id": research_id, **result}


@app.get("/api/v1/research/{run_id}")
def get_research(conn: Conn, run_id: int) -> dict[str, Any]:
    row = conn.execute(
        "SELECT research_id, config, result, created_at FROM research.research_runs WHERE run_id = %s ORDER BY research_id DESC LIMIT 1",
        (run_id,),
    ).fetchone()
    if row is None:
        raise LookupError(f"no research checks saved for run {run_id}")
    return {"research_id": row[0], "config": row[1], "created_at": row[3], **row[2]}


# ---------------------------------------------------------------- reports and assistant


@app.post("/api/v1/reports/{run_id}", status_code=201)
def create_report(conn: Conn, run_id: int) -> dict[str, Any]:
    return report.create(conn, run_id)


@app.get("/api/v1/reports/{report_id}/download")
def download_report(conn: Conn, report_id: int) -> Response:
    row = conn.execute("SELECT run_id, format, content FROM research.report_artifacts WHERE report_id = %s", (report_id,)).fetchone()
    if row is None:
        raise LookupError(f"report {report_id} not found")
    run_id, fmt, content = row
    ext, media = ("md", "text/markdown") if fmt == "markdown" else ("html", "text/html")
    return Response(
        content,
        media_type=f"{media}; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="run-{run_id}-report.{ext}"',
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
            "X-Content-Type-Options": "nosniff",
        },
    )


class AskIn(BaseModel):
    run_id: int
    question: str = Field(min_length=2, max_length=500)
    use_llm: bool = False


@app.post("/api/v1/assistant/ask")
def ask(conn: Conn, req: AskIn) -> dict[str, Any]:
    s = get_settings()
    if req.use_llm and s.llm_provider == "anthropic":
        ans = assistant.llm_answer(conn, req.run_id, req.question, assistant.AnthropicProvider(s.llm_model))
    else:
        ans = assistant.answer(conn, req.run_id, req.question)
        if req.use_llm:
            ans.note = "LLM summaries are off (LLM_PROVIDER=none); deterministic answer shown."
    return asdict(ans)


# ---------------------------------------------------------------- built frontend (single-container setup)

_web = get_settings().web_dist_dir
if _web is not None and (_web / "index.html").exists():
    web_root = _web.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        target = (web_root / path).resolve()
        if path and target.is_file() and web_root in target.parents:
            return FileResponse(target)
        return FileResponse(web_root / "index.html")
