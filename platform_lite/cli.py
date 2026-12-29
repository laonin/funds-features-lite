import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import unittest
from uuid import uuid4

from .ingest import load_config
from .quality import audit, write_report
from .store import initialize, lookup, materialize, reader
from .synthetic import generate


def _print(value, stream=None):
    stream = stream or sys.stdout
    try:
        print(value, file=stream)
    except UnicodeEncodeError:
        encoding = stream.encoding or "ascii"
        print(str(value).encode(encoding, "backslashreplace").decode(encoding), file=stream)


def _publish(directory, build):
    directory = Path(directory)
    directory.parent.mkdir(parents=True, exist_ok=True)
    root = directory.parent / f".features-lite-{uuid4().hex}"
    root.mkdir()
    try:
        stage, backup = root / "stage", root / "backup"
        stage.mkdir()
        result = build(stage)
        if directory.exists():
            directory.replace(backup)
        try:
            stage.replace(directory)
        except OSError:
            if backup.exists():
                backup.replace(directory)
            raise
        return result
    finally:
        shutil.rmtree(root)


def _build_stage(stage, accounts, frames, times, features=None, dataset=None,
                 export_sources=False):
    if export_sources:
        for table, frame in frames.items():
            frame.to_csv(stage / f"{table}.csv", index=False)
    with closing(sqlite3.connect(stage / "features.sqlite3")) as db:
        if dataset is None:
            initialize(db, accounts, frames)
        else:
            initialize(db, accounts, frames, features, dataset)
        materialize(db, times)
        report = audit(db)
        if report["status"] != "PASS":
            raise ValueError("reconciliation failed")
        write_report(report, stage)
        result = lookup(db, accounts[0], times[-1])
    return report, result


def demo(directory, seed):
    accounts, frames, times = generate(seed=seed)
    report, result = _publish(directory, lambda stage: _build_stage(
        stage, accounts, frames, times, export_sources=True))
    _print(json.dumps(result, indent=2, ensure_ascii=True))
    _print(f"{len(accounts)} synthetic accounts | {sum(map(len, frames.values()))} events | "
           f"{report['snapshots']} snapshots | {report['expected_cells']} values")
    return report


def build(directory, config):
    dataset, accounts, frames, features, times = load_config(config)
    report, result = _publish(directory, lambda stage: _build_stage(
        stage, accounts, frames, times, features, dataset))
    _print(json.dumps(result, indent=2, ensure_ascii=True))
    return report


def main():
    parser = argparse.ArgumentParser(description="Synthetic funds feature store")
    commands = parser.add_subparsers(dest="command")
    demo_cmd = commands.add_parser("demo", help="rebuild synthetic example")
    demo_cmd.add_argument("--seed", type=int, default=73)
    build_cmd = commands.add_parser("build", help="build from a JSON dataset declaration")
    build_cmd.add_argument("--config", type=Path, required=True)
    query_cmd = commands.add_parser("query", help="read feature values")
    query_cmd.add_argument("account")
    query_cmd.add_argument("at", help="ISO 8601 timestamp with timezone")
    query_cmd.add_argument("--exact", action="store_true", help="evaluate at requested time")
    audit_cmd = commands.add_parser("audit", help="reconcile the full grid")
    backfill_cmd = commands.add_parser("backfill", help="materialize UTC cutoffs in existing DB")
    backfill_cmd.add_argument("times", nargs="+")
    for sub in (demo_cmd, build_cmd, query_cmd, audit_cmd, backfill_cmd):
        sub.add_argument("--out", type=Path, default=Path("out"))
    commands.add_parser("test", help="run unit tests")
    args = parser.parse_args(sys.argv[1:] or ["demo"])
    if args.command == "test":
        tests = Path(__file__).resolve().parents[1] / "tests"
        suite = unittest.defaultTestLoader.discover(str(tests))
        return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1
    directory = args.out
    path = directory / "features.sqlite3"
    try:
        if args.command == "demo":
            report = demo(directory, args.seed)
        elif args.command == "build":
            report = build(directory, args.config)
        else:
            if not path.is_file():
                raise ValueError("database missing; run the demo first")
            if args.command == "backfill":
                with closing(sqlite3.connect(path)) as db:
                    materialize(db, args.times)
            with reader(path) as db:
                if args.command == "query":
                    _print(json.dumps(lookup(db, args.account, args.at, args.exact),
                                      indent=2, ensure_ascii=True))
                    return 0
                report = audit(db)
            write_report(report, directory)
        _print(f"{report['status']} | mismatches={report['mismatches']} | "
               f"drift_alerts={report['drift_alerts']} | report={directory / 'quality.html'}")
        return 1 if report["status"] == "FAIL" else 0
    except (OSError, LookupError, ValueError, OverflowError, sqlite3.Error,
            KeyError, TypeError, json.JSONDecodeError) as error:
        _print(f"error: {error}", stream=sys.stderr)
        return 2
