# Requirements traceability

Status: **DONE** = implemented and covered by a test or CI step; **PARTIAL** = implemented with a stated gap;
**NOT IMPLEMENTED** = not built. Tests are in `backend/tests/` (pytest), `frontend/src/test/` (vitest) and
`frontend/e2e/` (Playwright).

## A. Data ingestion and quality

| Requirement | Status | Evidence |
|---|---|---|
| Import OHLCV CSV/Parquet with symbol, timeframe, timezone | PARTIAL: CSV only; Parquet NOT IMPLEMENTED | `bars.read_bars`, `POST /api/v1/data/import`; test_upload_limits_and_validation, e2e "a rejected upload explains why" |
| Validate timestamps, sorting, duplicates, missing intervals, impossible OHLC, non-finite, zero/negative volume | DONE | test_every_injected_defect_is_detected, test_ohlc_rules, test_duplicates_and_order, test_file_level_rejections |
| Explicit timezone normalisation; keep source zone and conversion metadata | DONE | test_naive_times_use_the_declared_zone_and_dst, test_offsets_are_respected, test_nonexistent_and_ambiguous_local_times_are_rejected; `data_sources.source_timezone`, `timezone_conversion` |
| Quality report and gap audit; no silent filling | DONE | `data_quality_runs`, `GET /api/v1/data/quality`; test_hourly_gap_audit; Data page; e2e quality test |
| Synthetic sample, offline demo | DONE | `finrisk generate` / `demo`; test_sample_is_deterministic, test_committed_sample_matches_the_generator; CI regenerate + compare |

## B. Research and analytics

| Requirement | Status | Evidence |
|---|---|---|
| Descriptive stats, returns, volatility, drawdown, rolling volatility, moving averages, volume summaries | DONE | `indicators.py`; test_indicators.py |
| Configurable indicators with documented formulas and unit tests | DONE | `REGISTRY`, `GET /api/v1/indicators`, docs/methodology.md §2; hand-calculated tests |
| Strategy research as hypothesis sandbox | DONE | three strategies with stated hypotheses; warnings; risk notice everywhere |
| Explicit costs, spread, slippage, sizing, order timing, stop/target fill assumptions | DONE | `Assumptions` stored per run; test_hand_calculated_round_trip, test_stop_*, test_target_*, test_risk_per_trade_sizing, test_leverage_caps_risk_sizing |
| No look-ahead; documented later execution | DONE | test_no_look_ahead_future_bars_cannot_change_the_past, test_truncation_invariance, test_donchian_uses_previous_bars_only, test_signal_on_the_last_bar_is_never_filled |
| Chronological train/validation/test; document parameter search and multiple-testing risk | DONE | test_split_is_chronological_and_disjoint, test_selection_uses_training_data_only; caveat states N combinations |
| Trade count, win rate, avg win/loss, expectancy, profit factor, max drawdown, exposure, benchmark | DONE | test_curve_metrics_by_hand, test_trade_metrics_by_hand, test_benchmark_pays_the_same_costs |
| Sensitivity and bootstrap or walk-forward | DONE | test_walk_forward_folds_move_forward_without_overlap, test_cost_sensitivity_is_monotonic, test_bootstrap_is_seeded_and_brackets_the_mean |

## C. Explainable research assistant

| Requirement | Status | Evidence |
|---|---|---|
| Questions about the loaded data and reports | DONE | `POST /api/v1/assistant/ask`; test_topics |
| Cite exact report/table/period | DONE | test_metric_answer_quotes_the_saved_value_and_cites_it; vitest and e2e citation checks |
| No invented prices, results, trades, news | DONE | test_llm_reply_with_invented_numbers_is_rejected |
| Say news/macro is unavailable; no implied live awareness | DONE | test_news_forecasts_and_advice_are_refused |
| Deterministic report generator; optional LLM adapter | DONE (adapter not exercised against the real API: no key) | `report.py`, `assistant.AnthropicProvider`; test_llm_* use a fake provider |

## D. Risk and safety controls

| Requirement | Status | Evidence |
|---|---|---|
| No broker, live trading, order placement, credential storage | DONE | test_no_broker_or_order_code, test_api_has_no_order_or_credential_routes, test_network_access_is_limited_to_the_optional_llm_adapter |
| Hypothetical results with limitations and fee/slippage assumptions | DONE | Run page assumptions panel; report Assumptions and Limitations sections |
| Max drawdown and loss-streak warnings | DONE | test_warnings |
| Visible, configurable sizing; non-executing default mode | DONE | Backtest form; `mode` stored with every run |
| Prominent risk notice | DONE | Layout banner on every page (vitest "layout"), report header, README |

## Data model / persistence

| Requirement | Status | Evidence |
|---|---|---|
| instruments, data_sources, bars, data_quality_runs, indicator_configs, strategy_configs, backtest_runs, trades, equity_curve_points, metrics, report_artifacts | DONE (plus research_runs) | `sql/migrations/001_schema.sql` |
| File hash, timezone, timeframe, range, processing version per run | DONE | `backtest_runs` + `data_sources` columns; report Reproducibility section |
| Assumptions stored with the result | DONE | test_backtest_endpoints_and_assumptions_are_stored |

## API

| Endpoint | Status |
|---|---|
| POST /api/v1/data/import, GET /api/v1/data/quality, POST /api/v1/backtests, GET /api/v1/backtests/{id} | DONE (test_api.py) |
| GET /api/v1/metrics/{run_id}, GET /api/v1/equity-curve/{run_id}, POST /api/v1/reports/{run_id} | DONE (test_api.py) |
| Optional LLM summary only consumes persisted results | DONE: `fact_sheet` is built from stored rows only |

## Security and responsible use

| Requirement | Status | Evidence |
|---|---|---|
| Read-only research, no broker keys or execution code | DONE | safety tests |
| Validate and sandbox uploads; huge or malformed files | DONE | size/row limits before parsing, extension and symbol checks, base-name only; test_upload_limits_and_validation |
| No profitability claims | DONE | README and report wording; warnings |
| Disclose survivorship bias, gaps, costs, overfitting, sample limits | DONE | report Limitations section, README |
| No personal financial data or credentials | DONE | synthetic data only; gitleaks in CI; `.env.example` placeholders |

## Testing and Definition of Done

| Item | Status |
|---|---|
| Unit tests: indicators, returns, drawdown, sizing, OHLC validation | DONE |
| Backtest tests: timing, stop/target priority, spread/slippage, no look-ahead | DONE |
| Hand-calculated fixture | DONE (docs/methodology.md worked example) |
| Chronological split and leakage tests | DONE |
| Reproducibility test | DONE: test_same_data_and_config_reproduce_exactly; CI compares the regenerated sample report |
| CI offline with synthetic data | DONE |
| Offline sample loads and generates a full report | DONE: docs/sample-report.md |
| Gaps and invalid bars detected and displayed | DONE: Data page, e2e |
| Assumptions visible and in exported reports | DONE |
| Metrics traceable to persisted trades and equity; AI cannot invent values | DONE: test_metrics_are_traceable_to_persisted_trades_and_equity, test_llm_reply_with_invented_numbers_is_rejected |
| No broker execution or live trading | DONE |
| README: methodology, limitations, licensing, risk notice | DONE |
| Hosted deployment | DONE: https://finrisk-dn6p.onrender.com (Render free plan, Neon Postgres), verified 2026-12-17 (app loads; health, backtests, data sources return 200). Public-demo protection: per-IP write rate limit and `DEMO_READ_ONLY` uploads (test_writes_are_rate_limited_per_client, test_read_only_demo_refuses_uploads_but_keeps_samples) |
| Architecture diagram, ERD, API docs | DONE: [architecture.md](architecture.md) |
