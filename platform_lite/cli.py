import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest

from .quality import audit, write_report
from .store import initialize, lookup, materialize, reader
from .synthetic import generate


def demo(directory, seed):
    accounts, frames, times = generate(seed=seed)
    directory.mkdir(parents=True, exist_ok=True)
    # Publish each output only after the database and report have been built.
    with TemporaryDirectory(dir=directory) as scratch:
        tmp = Path(scratch)
        for table, frame in frames.items():
            frame.to_csv(tmp / f"{table}.csv", index=False)
        with closing(sqlite3.connect(tmp / "features.sqlite3")) as db:
            initialize(db, accounts, frames)
            materialize(db, times)
            report = audit(db)
            write_report(report, tmp)
            result = lookup(db, accounts[0], times[-1])
        for file in tmp.iterdir():
            file.replace(directory / file.name)
    print(json.dumps(result, indent=2))
    print(f"{len(accounts)} synthetic accounts | {sum(map(len, frames.values()))} events | "
          f"{report['snapshots']} snapshots | {report['expected_cells']} values")
    return report


def main():
    parser = argparse.ArgumentParser(description="Synthetic funds feature store")
    commands = parser.add_subparsers(dest="command")
    demo_cmd = commands.add_parser("demo", help="rebuild synthetic example")
    demo_cmd.add_argument("--seed", type=int, default=73)
    query_cmd = commands.add_parser("query", help="read feature values")
    query_cmd.add_argument("account")
    query_cmd.add_argument("at", help="ISO 8601 timestamp with timezone")
    query_cmd.add_argument("--exact", action="store_true", help="evaluate at requested time")
    audit_cmd = commands.add_parser("audit", help="reconcile the full grid")
    backfill_cmd = commands.add_parser("backfill", help="materialize UTC cutoffs in existing DB")
    backfill_cmd.add_argument("times", nargs="+")
    for sub in (demo_cmd, query_cmd, audit_cmd, backfill_cmd):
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
        else:
            if not path.is_file():
                raise ValueError("database missing; run the demo first")
            if args.command == "backfill":
                with closing(sqlite3.connect(path)) as db:
                    materialize(db, args.times)
            with reader(path) as db:
                if args.command == "query":
                    print(json.dumps(lookup(db, args.account, args.at, args.exact), indent=2))
                    return 0
                report = audit(db)
            write_report(report, directory)
        print(f"{report['status']} | mismatches={report['mismatches']} | "
              f"drift_alerts={report['drift_alerts']} | report={directory / 'quality.html'}")
        return 1 if report["status"] == "FAIL" else 0
    except (OSError, LookupError, ValueError, OverflowError, sqlite3.Error) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
