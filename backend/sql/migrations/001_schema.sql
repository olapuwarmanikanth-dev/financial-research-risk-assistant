-- Research store. Every result can be traced to persisted inputs: bars come from one data source
-- (file hash, zone, timeframe); every backtest run stores its full assumptions, the hash of the
-- bars it read, and the code and processing versions.
CREATE SCHEMA IF NOT EXISTS research;

CREATE TABLE research.instruments (
    instrument_id  serial PRIMARY KEY,
    symbol         text NOT NULL UNIQUE,
    name           text NOT NULL,
    is_synthetic   boolean NOT NULL,
    license_note   text NOT NULL
);

CREATE TABLE research.data_sources (
    source_id          serial PRIMARY KEY,
    instrument_id      integer NOT NULL REFERENCES research.instruments (instrument_id),
    file_name          text NOT NULL,
    file_sha256        char(64) NOT NULL,
    timeframe          text NOT NULL CHECK (timeframe IN ('1d', '1h')),
    source_timezone    text NOT NULL,
    timezone_conversion text NOT NULL,
    rows_read          integer NOT NULL,
    bars_loaded        integer NOT NULL,
    first_bar          timestamptz,
    last_bar           timestamptz,
    processing_version text NOT NULL,
    imported_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (instrument_id, timeframe, file_sha256)
);

-- One series per instrument and timeframe; a newer import of the same series replaces its bars.
CREATE TABLE research.bars (
    instrument_id integer NOT NULL REFERENCES research.instruments (instrument_id),
    timeframe     text    NOT NULL,
    ts            timestamptz NOT NULL,           -- bar open time, UTC
    open          double precision NOT NULL CHECK (open > 0),
    high          double precision NOT NULL,
    low           double precision NOT NULL,
    close         double precision NOT NULL CHECK (close > 0),
    volume        double precision NOT NULL CHECK (volume >= 0),
    source_id     integer NOT NULL REFERENCES research.data_sources (source_id) ON DELETE CASCADE,
    PRIMARY KEY (instrument_id, timeframe, ts),
    CHECK (high >= greatest(open, close) AND low <= least(open, close) AND low > 0)
);

CREATE TABLE research.data_quality_runs (
    quality_run_id     serial PRIMARY KEY,
    source_id          integer NOT NULL REFERENCES research.data_sources (source_id) ON DELETE CASCADE,
    created_at         timestamptz NOT NULL DEFAULT now(),
    processing_version text NOT NULL,
    summary            jsonb NOT NULL,
    issues             jsonb NOT NULL,
    gaps               jsonb NOT NULL
);

CREATE TABLE research.indicator_configs (
    indicator_key text PRIMARY KEY,
    name          text NOT NULL,
    formula       text NOT NULL,
    default_params jsonb NOT NULL
);

CREATE TABLE research.strategy_configs (
    strategy_config_id serial PRIMARY KEY,
    strategy           text NOT NULL,
    params             jsonb NOT NULL,
    description        text NOT NULL,
    UNIQUE (strategy, params)
);

CREATE TABLE research.backtest_runs (
    run_id             serial PRIMARY KEY,
    instrument_id      integer NOT NULL REFERENCES research.instruments (instrument_id),
    timeframe          text NOT NULL,
    strategy_config_id integer NOT NULL REFERENCES research.strategy_configs (strategy_config_id),
    assumptions        jsonb NOT NULL,
    period_start       timestamptz NOT NULL,
    period_end         timestamptz NOT NULL,
    source_id          integer NOT NULL REFERENCES research.data_sources (source_id),
    bars_sha256        char(64) NOT NULL,           -- hash of exactly the bars the run read
    code_version       text NOT NULL,
    processing_version text NOT NULL,
    warnings           jsonb NOT NULL,
    notes              jsonb NOT NULL,
    created_at         timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE research.trades (
    run_id        integer NOT NULL REFERENCES research.backtest_runs (run_id) ON DELETE CASCADE,
    trade_no      integer NOT NULL,
    entry_time    timestamptz NOT NULL,
    entry_price   double precision NOT NULL,
    exit_time     timestamptz NOT NULL,
    exit_price    double precision NOT NULL,
    quantity      integer NOT NULL CHECK (quantity > 0),
    gross_pnl     double precision NOT NULL,
    commission    double precision NOT NULL,
    spread_cost   double precision NOT NULL,
    slippage_cost double precision NOT NULL,
    net_pnl       double precision NOT NULL,
    return_pct    double precision NOT NULL,
    bars_held     integer NOT NULL,
    exit_reason   text NOT NULL CHECK (exit_reason IN ('signal', 'stop', 'target', 'end_of_period')),
    PRIMARY KEY (run_id, trade_no)
);

CREATE TABLE research.equity_curve_points (
    run_id             integer NOT NULL REFERENCES research.backtest_runs (run_id) ON DELETE CASCADE,
    ts                 timestamptz NOT NULL,
    equity             double precision NOT NULL,
    cash               double precision NOT NULL,
    position           integer NOT NULL,
    close              double precision NOT NULL,
    drawdown           double precision NOT NULL,
    benchmark          double precision NOT NULL,
    benchmark_drawdown double precision NOT NULL,
    PRIMARY KEY (run_id, ts)
);

CREATE TABLE research.metrics (
    run_id  integer NOT NULL REFERENCES research.backtest_runs (run_id) ON DELETE CASCADE,
    scope   text NOT NULL CHECK (scope IN ('strategy', 'benchmark')),
    key     text NOT NULL,
    value   double precision,                    -- NULL when undefined (for example profit factor with no losses)
    unit    text NOT NULL,
    PRIMARY KEY (run_id, scope, key)
);

CREATE TABLE research.research_runs (
    research_id   serial PRIMARY KEY,
    run_id        integer NOT NULL REFERENCES research.backtest_runs (run_id) ON DELETE CASCADE,
    config        jsonb NOT NULL,
    result        jsonb NOT NULL,
    code_version  text NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE research.report_artifacts (
    report_id   serial PRIMARY KEY,
    run_id      integer NOT NULL REFERENCES research.backtest_runs (run_id) ON DELETE CASCADE,
    format      text NOT NULL CHECK (format IN ('markdown', 'html')),
    content     text NOT NULL,
    sha256      char(64) NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
