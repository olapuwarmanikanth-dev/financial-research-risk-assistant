# Architecture, data model and API

The app runs as one container: a FastAPI backend that also serves the built React frontend, with PostgreSQL for storage. All market data is synthetic unless a user imports their own CSV. Nothing in the system connects to a broker or places orders.

## Components

```mermaid
flowchart LR
    U[Browser: React + Vite] -->|/api/v1 JSON| A[FastAPI app<br/>finrisk.api]
    A --> B[bars.py<br/>parse, validate, convert to UTC, gap audit]
    A --> BT[backtest.py<br/>signals at close t, fills at open t+1, costs]
    A --> R[research.py<br/>chronological split, walk-forward, sensitivity, bootstrap]
    A --> M[metrics.py + indicators.py]
    A --> RP[report.py + assistant.py<br/>deterministic text grounded in stored numbers]
    B & BT & R & RP --> S[store.py]
    S --> DB[(PostgreSQL<br/>schema research)]
    CLI[finrisk CLI<br/>migrate, generate, demo, report] --> S
```

- **Request flow:** a CSV, or the bundled synthetic sample, goes through `bars.read_bars`. That step:
  - rejects impossible OHLC values, duplicates and non-finite numbers;
  - converts naive timestamps from the stated time zone to UTC;
  - reports every missing interval without filling it.

  Accepted bars and a data-quality run are then stored together.
- **Backtest:** `signals_for` computes signals from data up to and including bar *t*. `run` then fills at the open of bar *t+1* and applies spread, slippage and commission. When a stop and a target are both hit on the same bar, the stop is taken first. Signals only use the past; `tests/test_backtest.py` covers this.
- **Reproducibility:** every run stores its assumptions, strategy parameters, source file, `code_version` (git SHA or `GIT_SHA`) and `processing_version`.
- **Assistant:** `LLM_PROVIDER=none` by default. Answers are built only from the stored metrics, trades and warnings of one run. An optional Anthropic mode (`LLM_PROVIDER=anthropic`, off by default) gets only those saved facts and must quote values verbatim; every number in its reply is checked against them, and if any number does not match, the reply is discarded and the deterministic answer is returned. The model cannot call tools, fetch data or act.

## Public-demo protection

Three settings protect a public deployment:

| Setting | Default | Effect |
|---|---|---|
| `WRITE_RATE_LIMIT_PER_MINUTE` | `30` | Every `POST /api/...` is limited per client IP over a sliding one-minute window. Over the limit the API returns `429` with `Retry-After`. Reads are never limited. `0` turns the limit off. |
| `DEMO_READ_ONLY` | `false` | When `true`, `POST /api/v1/data/import` (user CSV upload) returns `403`, and the UI replaces the upload form with a note. The bundled synthetic samples still load; reloading one that is already stored only records a new quality run. Backtests, research checks and reports stay available. |
| `TRUSTED_PROXY_HOPS` | `0` | How many proxies in front of the API append to `X-Forwarded-For`. The write limit is keyed on the n-th entry from the right (`finrisk/client_ip.py`), because entries further left are chosen by the client and Render's proxy appends rather than replaces. `0` ignores the header and uses the TCP peer; a header that is too short or not an IP address shares one bucket. On Render (client, Cloudflare, Render proxy) `render.yaml` sets `2`. That count is taken from Render's community pages, so check it after each deploy by sending POSTs with a different forged header each time and confirming they still get `429`. |

The hosted demo runs with `DEMO_READ_ONLY=true`. The limiter keeps its state in memory, which suits the single free-plan instance; several instances would need a shared store.

## Data model

```mermaid
erDiagram
    instruments ||--o{ data_sources : "imported as"
    instruments ||--o{ bars : has
    data_sources ||--o{ bars : "loaded from"
    data_sources ||--o{ data_quality_runs : "checked by"
    instruments ||--o{ backtest_runs : "tested on"
    data_sources ||--o{ backtest_runs : "uses"
    strategy_configs ||--o{ backtest_runs : "configures"
    backtest_runs ||--o{ trades : produces
    backtest_runs ||--o{ equity_curve_points : produces
    backtest_runs ||--o{ metrics : produces
    backtest_runs ||--o{ research_runs : "checked by"
    backtest_runs ||--o{ report_artifacts : "reported in"

    instruments {
        serial instrument_id PK
        text symbol UK
        boolean is_synthetic
        text license_note
    }
    data_sources {
        serial source_id PK
        int instrument_id FK
        text timeframe
        text source_timezone
        int rows_read
        int bars_loaded
        text processing_version
    }
    bars {
        int instrument_id FK
        text timeframe
        timestamptz ts
        float open
        float high
        float low
        float close
        float volume
        int source_id FK
    }
    data_quality_runs {
        serial quality_run_id PK
        int source_id FK
        jsonb summary
        jsonb issues
        jsonb gaps
    }
    indicator_configs {
        text indicator_key PK
        text formula
        jsonb default_params
    }
    strategy_configs {
        serial strategy_config_id PK
        text strategy
        jsonb params
    }
    backtest_runs {
        serial run_id PK
        int instrument_id FK
        int strategy_config_id FK
        int source_id FK
        jsonb assumptions
        text code_version
        jsonb warnings
    }
    trades {
        int run_id FK
        int trade_no
        timestamptz entry_time
        timestamptz exit_time
        float net_pnl
        text exit_reason
    }
    equity_curve_points {
        int run_id FK
        timestamptz ts
        float equity
        float drawdown
        float benchmark
    }
    metrics {
        int run_id FK
        text scope
        text key
        float value
        text unit
    }
    research_runs {
        serial research_id PK
        int run_id FK
        jsonb config
        jsonb result
    }
    report_artifacts {
        serial report_id PK
        int run_id FK
        text format
        text content
    }
```

The full DDL, with every check constraint and index, is in [`backend/sql/migrations/001_schema.sql`](../backend/sql/migrations/001_schema.sql). Child rows of a run are deleted with it (`ON DELETE CASCADE`).

## API

All routes are under `/api/v1` and return JSON unless noted. The interactive OpenAPI page is at `/docs` on a running server.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness and version |
| GET | `/settings` | Upload limits, `uploads_enabled`, LLM provider, risk notice |
| GET | `/indicators`, `/strategies` | Indicator formulas and strategy defaults |
| POST | `/data/import` | Multipart CSV upload (`file`, `symbol`, `timeframe`, `source_timezone`, `license_note`). Limits: 5 MB and 200,000 rows. Returns 413 / 422 with a reason; 403 in read-only demo mode. |
| POST | `/data/import-sample` | Load the bundled synthetic sample (`{"which": "clean"\|"dirty"}`) |
| GET | `/data/sources`, `/data/quality`, `/data/bars` | Imported sources, latest quality report, close/volume series |
| POST | `/backtests` | Run a backtest with explicit assumptions; returns `run_id` (201) |
| GET | `/backtests`, `/backtests/{run_id}` | Run list and run detail (assumptions, warnings, notes) |
| GET | `/metrics/{run_id}`, `/equity-curve/{run_id}`, `/trades/{run_id}` | Results of one run, with the buy-and-hold benchmark |
| POST / GET | `/research/{run_id}` | Run and read the robustness checks: chronological train/validation/test split, walk-forward, cost and parameter sensitivity, trade bootstrap (grid capped at 60 combinations) |
| POST | `/reports/{run_id}` | Build a Markdown or HTML report from stored results |
| GET | `/reports/{report_id}/download` | Download a report file |
| POST | `/assistant/ask` | Question about one run, answered only from that run's stored data |

Every `POST` is rate limited (see above). There are no authentication endpoints: the app keeps no accounts and no credentials.

---

Created and maintained by Manikanth Olapuwar. Official repository: https://github.com/olapuwarmanikanth-dev/financial-research-risk-assistant. See [NOTICE](../NOTICE).
