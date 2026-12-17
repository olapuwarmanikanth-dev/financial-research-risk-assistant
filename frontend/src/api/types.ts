export type Unit = "ratio" | "currency" | "number" | "trades" | "bars";
export interface MetricValue { value: number | null; unit: Unit }
export type MetricSet = Record<string, MetricValue>;
export interface Metrics { strategy: MetricSet; benchmark: MetricSet }

export interface Source {
  source_id: number;
  symbol: string;
  is_synthetic: boolean;
  license_note: string;
  file_name: string;
  file_sha256: string;
  timeframe: string;
  source_timezone: string;
  timezone_conversion: string;
  rows_read: number;
  bars_loaded: number;
  first_bar: string | null;
  last_bar: string | null;
  processing_version: string;
  imported_at: string;
  quality_run_id: number | null;
  is_current: boolean;
}

export interface Issue { rule: string; severity: "rejected" | "warning"; row: number | null; timestamp: string | null; detail: string }
export interface Gap { after: string; before: string; missing_bars: number }
export interface QualitySummary {
  rows_read: number;
  bars_loaded: number;
  rejected: number;
  warnings: number;
  gaps: number;
  missing_bars: number;
  timezone_conversion: string;
  source_timezone: string;
  calendar: string;
  first_bar_utc: string | null;
  last_bar_utc: string | null;
  issues_by_rule: Record<string, number>;
}
export interface Quality {
  quality_run_id: number;
  source_id: number;
  created_at: string;
  processing_version: string;
  summary: QualitySummary;
  issues: Issue[];
  gaps: Gap[];
  file_name: string;
  symbol: string;
}
export interface ImportResult extends QualitySummary { source_id: number; quality_run_id: number; already_loaded: boolean }

export interface Strategy { key: string; params: Record<string, number>; description: string }
export interface Indicator { key: string; name: string; formula: string; params: Record<string, number> }

export interface Assumptions {
  initial_capital: number;
  commission_bps: number;
  spread_bps: number;
  slippage_bps: number;
  sizing: "fixed_fraction" | "risk_per_trade";
  fraction: number;
  risk_per_trade: number;
  max_leverage: number;
  stop_loss_pct: number | null;
  take_profit_pct: number | null;
  periods_per_year: number;
  execution: string;
  same_bar_priority: string;
  mode: string;
}

export interface Run {
  run_id: number;
  symbol: string;
  is_synthetic: boolean;
  license_note: string;
  timeframe: string;
  strategy: string;
  params: Record<string, number>;
  description: string;
  assumptions: Assumptions;
  period_start: string;
  period_end: string;
  source_id: number;
  file_name: string;
  file_sha256: string;
  source_timezone: string;
  bars_sha256: string;
  code_version: string;
  processing_version: string;
  warnings: string[];
  notes: string[];
  created_at: string;
  metrics: Metrics;
}

export interface RunRow {
  run_id: number;
  symbol: string;
  timeframe: string;
  strategy: string;
  params: Record<string, number>;
  period_start: string;
  period_end: string;
  created_at: string;
  total_return: number | null;
  max_drawdown: number | null;
  warning_count: number;
}

export interface EquityPoint { ts: string; equity: number; position: number; drawdown: number; benchmark: number; benchmark_drawdown: number }
export interface Trade {
  trade_no: number;
  entry_time: string;
  entry_price: number;
  exit_time: string;
  exit_price: number;
  quantity: number;
  gross_pnl: number;
  commission: number;
  spread_cost: number;
  slippage_cost: number;
  net_pnl: number;
  return_pct: number;
  bars_held: number;
  exit_reason: "signal" | "stop" | "target" | "end_of_period";
}

export interface PeriodScore { total_return: number | null; sharpe: number | null; max_drawdown: number | null; trade_count: number | null; win_rate: number | null; profit_factor: number | null }
export interface Research {
  research_id: number;
  split: {
    periods: Record<"train" | "validation" | "test", [string, string]>;
    selection_rule: string;
    trials: number;
    selected_params: Record<string, number>;
    selected: Record<"train" | "validation" | "test", PeriodScore>;
    train_validation_rank_correlation: number | null;
    caveat: string;
  };
  trials_table: { params: Record<string, number>; train_sharpe: number | null; validation_sharpe: number | null }[];
  walk_forward: {
    train_bars: number;
    test_bars: number;
    trials_per_fold: number;
    folds: { train_period: [string, string]; test_period: [string, string]; params: Record<string, number>; train_sharpe: number | null; test: PeriodScore }[];
    out_of_sample_compounded_return: number;
    positive_folds: number;
  };
  cost_sensitivity: { cost_multiplier: number; total_return: number | null; sharpe: number | null; total_costs: number | null }[];
  parameter_sensitivity: { params: Record<string, number>; total_return: number | null; sharpe: number | null; max_drawdown: number | null; trade_count: number | null }[];
  bootstrap: {
    samples: number;
    seed?: number;
    trades?: number;
    mean_trade_return?: { p5: number; p50: number; p95: number };
    compounded_return?: { p5: number; p50: number; p95: number };
    probability_mean_below_zero?: number;
    note: string;
  };
}

export interface Citation { ref: string; table: string; keys: string[]; period: string }
export interface Answer { answer: string; citations: Citation[]; refused: boolean; source: "deterministic" | "llm"; note: string | null }
export interface ReportIds { markdown: { report_id: number; sha256: string }; html: { report_id: number; sha256: string } }
export interface Settings { llm_provider: "none" | "anthropic"; max_upload_bytes: number; max_upload_rows: number; uploads_enabled?: boolean; risk_notice: string; trading: string }
