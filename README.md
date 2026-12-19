# Financial research and risk assistant

**Live demo:** https://finrisk-dn6p.onrender.com (Render free plan + Neon Postgres, synthetic data only; uploads are turned off on the public demo). Verified 2026-12-17: app loads, health, backtests and data sources return 200. The first request after a quiet period can take 30–60 seconds.

> **Not financial advice.** Educational research tool. All results are hypothetical, computed on historical
> (in the demo: synthetic) data with the costs shown. Historical performance does not predict future results.
> There is no broker connection, no live trading, no order placement and no credential storage.

A read-only research lab for OHLCV data. It validates and audits imported bars, computes documented
indicators, backtests simple hypotheses with explicit costs and fill rules, checks how robust a result is
(chronological split, walk-forward, cost and parameter sensitivity, trade bootstrap), and writes a
reproducible report. An assistant answers questions about a saved run, quoting the stored numbers with a
citation to the table and period. It refuses advice, forecasts and anything about news or macro data,
because none of that is loaded.

Stack: Python 3.12, pandas, NumPy, FastAPI, PostgreSQL 16 (psycopg 3), React + TypeScript (Vite), pytest,
vitest, Playwright. Charts are hand-built SVG (crosshair, keyboard reading, table view), so Plotly is not used.

![Run detail: results against buy and hold, equity and drawdown curves](docs/screenshots/03-run-detail.png)

## What it does

| Area | Behaviour |
|---|---|
| Import | CSV upload (≤ 5 MB, ≤ 200,000 rows, `.csv` only) with symbol, timeframe (`1d`/`1h`) and source time zone. Naive timestamps are localised to the declared IANA zone; DST-nonexistent or ambiguous times are rejected, not guessed. Stored in UTC with the source zone and conversion note. |
| Quality audit | Rejects invalid timestamps, non-numeric or non-finite values, non-positive prices, impossible OHLC, negative volume, exact and conflicting duplicates. Warns on zero volume, unsorted files and moves above 25%. Gap audit on a weekday (1d) or 24×7 (1h) calendar. **Nothing is filled or interpolated.** Every import records a quality run, even when the same file (same SHA-256) was already loaded. |
| Indicators | Simple/log returns, SMA, EMA (SMA-seeded), RSI (Wilder), true range, ATR, rolling volatility, Bollinger bands, Donchian channel (previous bars only), drawdown, volume summary. Formulas are served by `GET /api/v1/indicators` and shown in the app. |
| Backtest | Long-only, event-driven. Signal at the close of bar *t*, fill at the open of bar *t+1*. Half-spread + slippage (adverse) + commission on every fill. Fixed-fraction or risk-per-trade sizing, leverage cap, optional stop/target (stop first when both are reachable in a bar; gaps fill at the open). Buy and hold benchmark pays the same costs. |
| Metrics | Total return, CAGR, volatility, Sharpe and Sortino (rf = 0), max drawdown and its length, trade count, win rate, average win/loss, expectancy, profit factor, exposure, longest losing streak, costs paid. Warnings for drawdown ≤ −20%, ≥ 5 losses in a row, fewer than 30 trades, and under-performing buy and hold. |
| Robustness | 60/20/20 chronological split with parameters picked on training only (Sharpe), the number of combinations tried stated next to the result; walk-forward (756 train / 252 test bars); cost multipliers 0×–4×; full-period results for every parameter combination (sensitivity); seeded bootstrap of trade returns. |
| Report | Deterministic Markdown and HTML, stored with their SHA-256: risk notice, assumptions, metrics, warnings, trades, data quality, robustness checks, limitations and reproducibility hashes. Every section has an anchor (`[run-1-metrics]`) that the assistant cites. |
| Assistant | Deterministic by default. Optional LLM summary (`LLM_PROVIDER=anthropic`) only sees the stored facts; a reply containing a number that is not in those facts is discarded, and advice questions never reach the model. Off by default and not exercised in CI (no paid keys). |

## Quick start

Docker (one command, synthetic data, no network needed at runtime):

```sh
cp .env.example .env        # set POSTGRES_PASSWORD
docker compose up --build   # http://localhost:8000
```

Local:

```sh
cd backend
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -c requirements.lock -e ".[dev]"
# backend/.env: DATABASE_URL=postgresql://...  (see .env.example)
finrisk demo --serve          # loads the sample, saves 3 runs + robustness checks, serves the API on :8000
cd ../frontend && npm ci && npm run dev    # http://localhost:5173
```

Other commands: `finrisk generate | migrate | import FILE --symbol S --timeframe 1d --tz America/New_York |
backtest --strategy sma_cross --params '{"fast":20,"slow":100}' | research RUN_ID | report RUN_ID`.

## Demo results (synthetic, seed 7)

From [docs/sample-report.md](docs/sample-report.md), which CI regenerates and compares:
SMA cross 20/100 on `SYNTH-A`, 2016-01-04 to 2025-12-31, default costs (1 bps commission, 5 bps spread,
2 bps slippage): total return **203.52%** against **291.95%** for buy and hold, max drawdown −17.21% (buy and
hold −25.61%), Sharpe 0.92 (0.96), 16 trades. The split test picked fast=30/slow=200 out of 12 combinations;
3 of 7 walk-forward folds were positive. In short: on this series the hypothesis does not beat holding, and
16 trades are too few to judge. These are numbers about generated data, not about any market.

## Methodology and limitations

Full formulas and a hand-checked worked example are in [docs/methodology.md](docs/methodology.md).
Architecture, data model (ERD) and API reference are in [docs/architecture.md](docs/architecture.md).
Requirement-by-requirement status is in [docs/requirements-traceability.md](docs/requirements-traceability.md).

Known limitations, stated in every report as well:

- **Synthetic data.** The demo series is a regime-switching random walk. It has no dividends, splits,
  corporate actions, halts or holidays, so the gap audit's weekday calendar flags holidays as gaps in real data.
- **Survivorship bias.** Only the instruments you load exist; a delisted symbol is simply absent.
- **Execution model.** Fills at the next open with fixed bps costs; no market impact, partial fills, borrow,
  financing or tax. Long-only, one position at a time.
- **Overfitting.** Every parameter combination tried is a test; the best of N on one history is biased upward.
  The split test reports N, and the walk-forward and bootstrap are there to show how fragile a result is.
- **Bootstrap** treats trades as independent; real returns cluster, so it understates risk.
- **Small samples.** Fewer than 30 trades is flagged; below 10 per period the split caveat says so.

## Data licensing

The committed sample in `data/sample/` is generated by `finrisk generate` (seed 7) and carries no third-party
licence; CI checks that it is byte-identical to the generator's output. Uploaded files are stored with the
licence note the user enters; the tool does not verify it. No proprietary, customer or personal financial data
and no credentials are in this repository.

## Safety by design

- No broker SDKs, order endpoints or credential fields. `tests/test_safety.py` scans the source and the route
  table for them, and checks that the only outbound network code is the optional LLM adapter.
- Uploads: size and row limits are enforced before parsing; file names are reduced to their base name; symbols
  must match `[A-Za-z0-9][A-Za-z0-9._-]{0,19}`. Report downloads send `Content-Security-Policy` and `nosniff`.
- Public demo: every `POST` is rate limited per client IP (`WRITE_RATE_LIMIT_PER_MINUTE`, default 30; `429` + `Retry-After`), and `DEMO_READ_ONLY=true` turns off CSV uploads on the hosted demo while the synthetic samples, backtests and reports keep working.
- `reset-db` refuses any database whose name does not end in `_test` or `_e2e` unless `--force` is given.

## Tests

| Suite | Count | What |
|---|---|---|
| Backend (pytest, real PostgreSQL) | 75 | indicators by hand, OHLC/time-zone/duplicate validation, every injected defect, hand-calculated trade, stop/target priority, gap fills, no-look-ahead (future bars cannot change past signals or fills), chronological split and leakage, reproducibility, API, assistant grounding, safety scans, demo rate limit and read-only uploads |
| Frontend (vitest) | 14 | pages against a mocked API, form payloads, chart ticks and keyboard reading |
| End-to-end (Playwright) | 8 | real API + database: quality report, rejected upload, demo run figures, assistant refusal and citation, report download, new risk-sized backtest, mobile layout |

CI (GitHub Actions) runs all of them offline, plus ruff, mypy (strict), oxlint, tsc, a sample-reproducibility
check, a Docker compose smoke test and a gitleaks scan.

## Not done / deferred

- Parquet import: **NOT IMPLEMENTED** (CSV only).
- LLM summary: implemented behind a flag but **not run** (no API key used in this project).

## Troubleshooting

- `pip install` refuses the package: the backend needs Python 3.12 exactly (`requires-python = ">=3.12,<3.13"`).
- `connection refused` from the API or tests: check that PostgreSQL 16 is running and that `DATABASE_URL` (and `TEST_DATABASE_URL` for tests) point to it. The Docker option starts its own database.
- `finrisk` is not found: activate the virtual environment where the package was installed with `pip install -e`.
- The UI loads but every request fails: the Vite dev server proxies `/api` to `http://localhost:8000`. Start the API first, or set `API_PORT` if it runs on another port.

## Creator

Created and maintained by **Manikanth Olapuwar**: [LinkedIn](https://www.linkedin.com/in/manikanth-olapuwar-6aa813324)

Official repository: https://github.com/olapuwarmanikanth-dev/financial-research-risk-assistant. © 2026 Manikanth Olapuwar. See the [license](LICENSE) for permitted use and redistribution, and [NOTICE](NOTICE) and [PROVENANCE.md](PROVENANCE.md) for attribution and how to check a copy's origin.
