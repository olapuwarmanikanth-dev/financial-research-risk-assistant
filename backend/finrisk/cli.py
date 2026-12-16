"""finrisk command line: generate | migrate | reset-db | import | backtest | research | report | demo | serve."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from finrisk import backtest as bt
from finrisk import report, research, store
from finrisk.bars import read_bars
from finrisk.config import REPO_DIR, get_settings
from finrisk.db import connect, migrate, reset
from finrisk.generate import SampleSpec, write_dirty_sample, write_sample

DEMO_SPACE = {"fast": [10, 20, 30, 50], "slow": [100, 150, 200]}


def _conn() -> Any:
    return connect(get_settings().database_url)


def cmd_generate(args: argparse.Namespace) -> int:
    folder = Path(args.out)
    clean = write_sample(SampleSpec(seed=args.seed), folder)
    dirty = write_dirty_sample(clean, folder)
    print(f"wrote {clean} and {dirty} (synthetic, seed {args.seed})")
    return 0


def cmd_migrate(_: argparse.Namespace) -> int:
    with _conn() as conn:
        applied = migrate(conn)
        store.seed_reference_data(conn)
    print("applied:", ", ".join(applied) or "nothing (up to date)")
    return 0


def cmd_reset(args: argparse.Namespace) -> int:
    url = get_settings().database_url
    name = url.rsplit("/", 1)[-1].split("?")[0]
    if not args.yes:
        print("refusing: pass --yes to drop all research data", file=sys.stderr)
        return 2
    if not (name.endswith(("_test", "_e2e")) or args.force):
        print(f"refusing to reset '{name}' (not *_test/*_e2e); add --force if you mean it", file=sys.stderr)
        return 2
    with _conn() as conn:
        reset(conn)
        store.seed_reference_data(conn)
    print(f"reset {name}")
    return 0


def _import_file(conn: Any, path: Path, symbol: str, timeframe: str, tz: str, synthetic: bool, license_note: str) -> dict[str, Any]:
    data = path.read_bytes()
    result = read_bars(data, source_timezone=tz, timeframe=timeframe, max_rows=get_settings().max_upload_rows)
    return store.save_import(
        conn, result, symbol=symbol, file_name=path.name, file_bytes=data, synthetic=synthetic, license_note=license_note
    )


def cmd_import(args: argparse.Namespace) -> int:
    with _conn() as conn:
        out = _import_file(conn, Path(args.file), args.symbol, args.timeframe, args.tz, args.synthetic, args.license)
    print(json.dumps(out, indent=2, default=str))
    return 0


def run_backtest(conn: Any, symbol: str, timeframe: str, strategy: str, params: dict[str, Any], a: bt.Assumptions) -> int:
    df, source_id = store.load_bars(conn, symbol, timeframe)
    result = bt.run(df, bt.signals_for(df, strategy, params), a)
    return store.save_run(
        conn,
        symbol=symbol,
        timeframe=timeframe,
        strategy=strategy,
        params=params,
        assumptions=a,
        result=result,
        source_id=source_id,
        bars_sha256=store.bars_digest(df),
    )


def cmd_backtest(args: argparse.Namespace) -> int:
    params = json.loads(args.params)
    a = bt.Assumptions(
        commission_bps=args.commission_bps,
        spread_bps=args.spread_bps,
        slippage_bps=args.slippage_bps,
        stop_loss_pct=args.stop,
        take_profit_pct=args.target,
    )
    with _conn() as conn:
        run_id = run_backtest(conn, args.symbol, args.timeframe, args.strategy, params, a)
        m = store.get_metrics(conn, run_id)
    s = {k: v["value"] for k, v in m["strategy"].items()}
    print(json.dumps({"run_id": run_id, "strategy": s}, indent=2))
    return 0


def run_research(conn: Any, run_id: int, space: dict[str, list[Any]]) -> int:
    run = store.get_run(conn, run_id)
    if run is None:
        raise SystemExit(f"run {run_id} not found")
    a = bt.Assumptions(**{k: v for k, v in run["assumptions"].items() if k in bt.Assumptions.__dataclass_fields__})
    df, _ = store.load_bars(conn, run["symbol"], run["timeframe"])
    split = research.split_test(df, run["strategy"], space, a)
    result = {
        "split": {k: v for k, v in split.items() if k != "all_trials"},
        "trials_table": [
            {"params": t["params"], "train_sharpe": t["train"]["sharpe"], "validation_sharpe": t["validation"]["sharpe"]}
            for t in split["all_trials"]
        ],
        "walk_forward": research.walk_forward(df, run["strategy"], space, a),
        "cost_sensitivity": research.cost_sensitivity(df, run["strategy"], run["params"], a),
        "parameter_sensitivity": research.parameter_sensitivity(df, run["strategy"], space, a),
        "bootstrap": research.bootstrap_trades([t["return_pct"] for t in store.get_trades(conn, run_id)]),
    }
    return store.save_research(conn, run_id, {"space": space}, result)


def cmd_research(args: argparse.Namespace) -> int:
    with _conn() as conn:
        rid = run_research(conn, args.run_id, json.loads(args.space))
    print(f"research run {rid} saved for backtest run {args.run_id}")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    with _conn() as conn:
        title, blocks = report.build(conn, args.run_id)
        report.create(conn, args.run_id)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report.to_markdown(title, blocks), encoding="utf-8", newline="\n")
    print(f"wrote {out}")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    """Offline demo: synthetic data -> quality audit -> backtests -> research checks -> report."""
    s = get_settings()
    if not (s.sample_dir / "SYNTH-A_1d.csv").exists():
        write_dirty_sample(write_sample(SampleSpec(), s.sample_dir), s.sample_dir)
    with _conn() as conn:
        migrate(conn)
        store.seed_reference_data(conn)
        for symbol in ("SYNTH-A", "SYNTH-DIRTY"):
            out = _import_file(conn, s.sample_dir / f"{symbol}_1d.csv", symbol, "1d", "America/New_York", True, store.SYNTHETIC_LICENSE)
            print(f"{symbol}: {out['bars_loaded']} bars, {out['rejected']} rejected, {out['gaps']} gaps")
        existing = conn.execute("SELECT count(*) FROM research.backtest_runs").fetchone()
        if existing and existing[0] == 0:
            run_id = run_backtest(conn, "SYNTH-A", "1d", "sma_cross", {"fast": 20, "slow": 100}, bt.Assumptions())
            run_research(conn, run_id, DEMO_SPACE)
            run_backtest(conn, "SYNTH-A", "1d", "rsi_reversion", {}, bt.Assumptions(stop_loss_pct=0.08))
            run_backtest(
                conn,
                "SYNTH-A",
                "1d",
                "breakout",
                {},
                bt.Assumptions(sizing="risk_per_trade", stop_loss_pct=0.1, take_profit_pct=0.3),
            )
            print(f"demo runs saved (first run {run_id})")
        else:
            print("runs already exist; not adding demo runs")
        if args.report:
            first = conn.execute("SELECT min(run_id) FROM research.backtest_runs").fetchone()
            assert first is not None
            title, blocks = report.build(conn, int(first[0]))
            Path(args.report).write_text(report.to_markdown(title, blocks), encoding="utf-8", newline="\n")
            print(f"wrote {args.report}")
    if args.serve:
        import uvicorn

        uvicorn.run("finrisk.api:app", host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="finrisk", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="write the synthetic sample files")
    g.add_argument("--out", default=str(get_settings().sample_dir))
    g.add_argument("--seed", type=int, default=7)
    g.set_defaults(func=cmd_generate)

    sub.add_parser("migrate", help="create or update the schema").set_defaults(func=cmd_migrate)
    r = sub.add_parser("reset-db", help="drop and recreate the schema (test databases only)")
    r.add_argument("--yes", action="store_true")
    r.add_argument("--force", action="store_true")
    r.set_defaults(func=cmd_reset)

    i = sub.add_parser("import", help="validate and load an OHLCV CSV")
    i.add_argument("file")
    i.add_argument("--symbol", required=True)
    i.add_argument("--timeframe", choices=["1d", "1h"], required=True)
    i.add_argument("--tz", required=True, help="IANA zone of naive timestamps, e.g. America/New_York")
    i.add_argument("--synthetic", action="store_true")
    i.add_argument("--license", default="Provided by the user; licence not verified by this tool.")
    i.set_defaults(func=cmd_import)

    b = sub.add_parser("backtest", help="run and save a backtest")
    b.add_argument("--symbol", default="SYNTH-A")
    b.add_argument("--timeframe", default="1d")
    b.add_argument("--strategy", choices=sorted(bt.STRATEGIES), default="sma_cross")
    b.add_argument("--params", default="{}", help='JSON, e.g. {"fast": 20, "slow": 100}')
    b.add_argument("--commission-bps", type=float, default=1.0)
    b.add_argument("--spread-bps", type=float, default=5.0)
    b.add_argument("--slippage-bps", type=float, default=2.0)
    b.add_argument("--stop", type=float, default=None)
    b.add_argument("--target", type=float, default=None)
    b.set_defaults(func=cmd_backtest)

    rs = sub.add_parser("research", help="split test, walk-forward, sensitivity and bootstrap for a run")
    rs.add_argument("run_id", type=int)
    rs.add_argument("--space", default=json.dumps(DEMO_SPACE))
    rs.set_defaults(func=cmd_research)

    rp = sub.add_parser("report", help="write the Markdown report for a run (and store md + html)")
    rp.add_argument("run_id", type=int)
    rp.add_argument("--output", default=str(REPO_DIR / "docs" / "sample-report.md"))
    rp.set_defaults(func=cmd_report)

    d = sub.add_parser("demo", help="offline demo: sample data, backtests, research, report; optionally serve")
    d.add_argument("--report", default=None, help="also write the first run's report to this path")
    d.add_argument("--serve", action="store_true")
    d.add_argument("--host", default="127.0.0.1")
    d.add_argument("--port", type=int, default=8000)
    d.set_defaults(func=cmd_demo)

    args = p.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
