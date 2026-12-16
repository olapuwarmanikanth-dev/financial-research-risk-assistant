# Methodology

Everything here is implemented in `backend/finrisk/` and covered by tests named in brackets. Notation:
`O, H, L, C, V` are a bar's open, high, low, close and volume; bar times are the bar **open**, stored in UTC.

## 1. Data and time zones (`bars.py`)

- Timestamps with an offset keep it. Naive timestamps are read in the declared IANA zone (default
  `America/New_York`) and converted to UTC. A naive time that does not exist or is ambiguous at a DST change
  is rejected (`invalid_timestamp`) instead of being guessed. [test_naive_times_use_the_declared_zone_and_dst,
  test_nonexistent_and_ambiguous_local_times_are_rejected]
- A bar is rejected for: invalid timestamp, non-numeric or non-finite value, any price ≤ 0,
  `H < max(O, C)` or `L > min(O, C)` or `H < L`, `V < 0`, an exact duplicate (later copy), or a conflicting
  duplicate (same time, different values: every copy is rejected, since neither can be trusted).
- Warnings (bar kept): `V = 0`, file not sorted (sorted on import), close-to-close move above 25%.
- Gap audit: the expected calendar is every weekday for `1d` (compared on local dates, so DST does not move
  bars across days) and every hour for `1h`. Each run of missing bars is listed. **Missing bars are never
  filled**; a rejected bar therefore also appears as a gap.
- Each import stores the file's SHA-256, source zone, conversion note, row counts and `processing_version`.

## 2. Indicators (`indicators.py`)

| Indicator | Formula (value at bar *t* uses bars ≤ *t* only) |
|---|---|
| Simple return | `r_t = C_t / C_{t-1} − 1` |
| Log return | `ln(C_t / C_{t-1})` |
| SMA(n) | `mean(C_{t-n+1..t})` |
| EMA(n) | `α = 2/(n+1)`; seeded with SMA(n) at bar n−1, then `EMA_t = α·C_t + (1−α)·EMA_{t-1}` |
| RSI(n), Wilder | gains/losses of `ΔC`; averages seeded with their n-bar mean, then `avg_t = (avg_{t-1}·(n−1) + x_t)/n`; `RSI = 100 − 100/(1 + avgGain/avgLoss)`, 100 when avgLoss = 0 |
| True range | `max(H_t − L_t, |H_t − C_{t-1}|, |L_t − C_{t-1}|)` |
| ATR(n) | Wilder average of true range |
| Rolling volatility(n) | `std(log returns over n bars, ddof=1) · √periods_per_year` |
| Bollinger(n, k) | `SMA(n) ± k · std(C, n, ddof=0)` |
| Donchian(n) | `max(H)` / `min(L)` over bars `t−n..t−1` (previous bars only, so a breakout of today's bar is possible) |
| Drawdown | `C_t / max(C_{≤t}) − 1` |

[test_truncation_invariance] recomputes every indicator on data cut at many points and checks that values up
to the cut never change, which is the definition of no look-ahead for an indicator.

## 3. Backtest (`backtest.py`)

**Timing.** A strategy emits `enter` / `exit` at the close of bar *t*. The order fills at the **open of bar
t+1**. A signal on the last bar is never filled; an open position is closed at the last close
(`end_of_period`). [test_signal_on_the_last_bar_is_never_filled, test_no_look_ahead_future_bars_cannot_change_the_past]

**Costs per fill**, with `s` = spread bps, `p` = slippage bps, `c` = commission bps (all ÷ 10,000):

```
buy fill  = ref × (1 + s/2 + p)        sell fill = ref × (1 − s/2 − p)
commission = quantity × fill × c
```

**Sizing** (equity at the previous close `E`, buy fill `F`):

```
fixed_fraction:  n = floor(E × fraction / (F × (1 + c)))
risk_per_trade:  n = floor(E × risk / (F × stop_pct))        (stop required)
both:            n = min(n, floor(E × max_leverage / (F × (1 + c))))
```

**Stops and targets.** Stop = `F × (1 − stop_pct)`, target = `F × (1 + target_pct)`, checked from the entry bar
on against each bar's low/high. If the open is already past a level, the fill is at the open (worse for a stop,
better for a target). If both are reachable in one bar, the stop is assumed to fill first, because bar data
cannot tell which came first. [test_stop_wins_when_stop_and_target_share_a_bar, test_stop_gapped_through_fills_at_the_open]

**Benchmark.** Buy as many shares as the initial capital allows at the first open of the window, sell at the last close, same spread, slippage and commission.

### Worked example (the fixture in `tests/test_backtest.py`)

Capital 10,000; commission 10 bps, spread 20 bps, slippage 10 bps, so a buy fills at `ref × 1.002`, a sell at
`ref × 0.998`, commission 0.1%.

| Bar | O | H | L | C | Event |
|---|---|---|---|---|---|
| t0 | 100 | 101 | 99 | 100 | enter signal at the close |
| t1 | 100 | 103 | 99 | 102 | buy at the open: fill 100.2 |
| t2 | 102 | 106 | 101 | 105 | exit signal at the close |
| t3 | 104 | 104 | 100 | 101 | sell at the open: fill 103.792 |

- Quantity: `floor(10,000 / (100.2 × 1.001)) = 99`.
- Gross P&L on reference prices: `99 × (104 − 100) = 396`.
- Spread: `99 × 0.001 × (100 + 104) = 20.196`; slippage, the same: `20.196`.
- Commission: `99 × 100.2 × 0.001 + 99 × 103.792 × 0.001 = 9.9198 + 10.275408 = 20.195208`.
- Net: `396 − 20.196 − 20.196 − 20.195208 = 335.412792`, which also equals `99 × (103.792 − 100.2) − 20.195208`.
- Return on capital committed: `335.412792 / (99 × 100.2 + 9.9198)`.
- Equity: 10,000 at t0 (no position yet), `10,000 − 9,919.8 − 9.9198 + 99 × 102` at t1, 10,335.412792 at the end.

[test_hand_calculated_round_trip asserts every line above.]

## 4. Metrics (`metrics.py`)

From the stored equity curve `E_t` (marked at each close) and per-bar returns `r_t = E_t / E_{t-1} − 1`:

| Metric | Definition |
|---|---|
| Total return | `E_last / E_0 − 1` |
| CAGR | `(E_last / E_0)^(1/years) − 1`, years = calendar days / 365.25 |
| Volatility | `std(r, ddof=1) · √P` (P = periods per year, 252 for daily) |
| Sharpe (rf = 0) | `mean(r) / std(r) · √P` |
| Sortino (rf = 0) | `mean(r) / √mean(min(r, 0)²) · √P` |
| Max drawdown | `min(E_t / max(E_{≤t}) − 1)`; longest drawdown = longest run of bars below the previous peak |
| Exposure | share of bars with a position |

From the stored trades (net of all costs): win rate (net P&L > 0), average win, average loss, expectancy
(mean net P&L, and mean return %), profit factor (`Σ wins / |Σ losses|`, undefined without losses), longest
losing streak, average bars held, total costs. [test_metrics_are_traceable_to_persisted_trades_and_equity
recomputes them from the database rows.]

Warnings are attached to the run when max drawdown ≤ −20%, ≥ 5 losses in a row, fewer than 30 trades, or the
strategy returns less than buy and hold.

## 5. Robustness checks (`research.py`)

- **Chronological split** 60/20/20 by bar count, disjoint and ordered. Each combination of the parameter grid is
  scored on the **training** bars only; the highest training Sharpe is chosen and then evaluated once on
  validation and test. Indicators for a later period can see earlier bars (warm-up), never later ones.
  The result states how many combinations were tried and the rank correlation between training and validation
  Sharpe across all of them (near zero means the ranking does not carry over). [test_selection_uses_training_data_only]
- **Walk-forward**: 756 training bars, 252 test bars, stepping by 252; parameters re-chosen in every fold.
  Out-of-sample returns are compounded across folds.
- **Cost sensitivity**: the run repeated with costs × 0, 0.5, 1, 2, 4.
- **Parameter sensitivity**: every grid combination on the full period, to show whether the chosen one sits on a
  plateau or a spike.
- **Bootstrap**: 2,000 resamples (seed 11) of trade returns with replacement; 5th/50th/95th percentiles of the
  mean trade return and of the compounded return, and the share of resamples with a negative mean. Assumes
  independent trades.

## 6. Reproducibility

Every run stores the assumptions (JSON), strategy parameters, the source file's SHA-256, a SHA-256 of the exact
bars used, the code version (package version + git commit) and the processing version. The same bars, settings
and code give identical trades and metrics. [test_same_data_and_config_reproduce_exactly] CI also regenerates
the sample data and the sample report and fails if either differs from the committed copy.
