from datetime import datetime, timezone, timedelta
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import unittest
from uuid import uuid4

import pandas as pd

from platform_lite.definitions import (ColumnSpec, DatasetSpec, Feature, FilterSpec,
                                       TableSpec, FUNDS_DATASET)
from platform_lite.quality import audit, psi, write_report
from platform_lite.store import initialize, iso, lookup, materialize, micros, reader
from platform_lite.synthetic import COLUMNS, generate
import run as launcher

T = datetime(2026, 1, 2, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def workspace_temp():
    path = ROOT / f".test-{uuid4().hex}"
    path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path)
A = "SIM-A"
B = "SIM-B"
HOUR = timedelta(hours=1)
EPS = timedelta(microseconds=1)


def fixture():
    rows = [
        ("old", A, T-HOUR-EPS, T-HOUR, 100),
        ("left", A, T-HOUR, T-HOUR, 2),
        ("visible", A, T-EPS, T, 3),
        ("late", A, T-EPS, T+EPS, 5),
        ("right", A, T, T, 7),
        ("future", A, T+HOUR, T+HOUR, 300),
    ]
    return {"deposits": pd.DataFrame(columns=COLUMNS),
            "withdrawals": pd.DataFrame(rows, columns=COLUMNS)}


DEFS = (Feature("count", "withdrawals", 3600, "count"),
        Feature("count", "withdrawals", 60, "count", 2),
        Feature("total", "withdrawals", 3600, "sum"),
        Feature("peak", "withdrawals", 3600, "max"),
        Feature("incoming", "deposits", 3600, "sum"))


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        initialize(self.db, [A, B], fixture(), DEFS)
        materialize(self.db, [T+HOUR, T])

    def test_bounds_and_parallel_versions(self):
        self.assertEqual(lookup(self.db, A, T)["features"],
                         {"count@v1": 2, "count@v2": 1, "total@v1": 5,
                          "peak@v1": 3, "incoming@v1": 0})

    def test_snapshot_and_exact(self):
        snap = lookup(self.db, A, T+EPS)
        exact = lookup(self.db, A, T+EPS, exact=True)
        self.assertEqual(snap["features"]["total@v1"], 5)
        self.assertEqual(snap["age_seconds"], 0.000001)
        self.assertEqual(exact["features"]["total@v1"], 15)
        self.assertEqual(exact["as_of"], "2026-01-02T00:00:00.000001Z")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM ticks").fetchone()[0], 2)

    def test_empty_and_unavailable(self):
        self.assertEqual(set(lookup(self.db, B, T)["features"].values()), {0})
        with self.assertRaises(LookupError):
            lookup(self.db, "SIM-unknown", T)
        with self.assertRaises(LookupError):
            lookup(self.db, A, T-EPS)

    def test_idempotence(self):
        original = self.db.execute("SELECT * FROM snapshots ORDER BY 1,2,3,4").fetchall()
        materialize(self.db, [T, T, T+HOUR])
        self.assertEqual(original, self.db.execute(
            "SELECT * FROM snapshots ORDER BY 1,2,3,4").fetchall())

    def test_future_and_late_perturbation(self):
        before = lookup(self.db, A, T)
        with self.db:
            self.db.execute("UPDATE withdrawals SET units=99999 WHERE event_id IN ('late','future','right')")
        materialize(self.db, [T])
        self.assertEqual(lookup(self.db, A, T), before)

    def test_atomic_retry(self):
        self.db.execute("""CREATE TRIGGER fail_test BEFORE INSERT ON snapshots
            WHEN NEW.asof_us > %d BEGIN SELECT RAISE(ABORT, 'simulated failure'); END""" % micros(T))
        with self.assertRaises(sqlite3.IntegrityError):
            materialize(self.db, [T-EPS, T+EPS])
        self.assertEqual(self.db.execute("SELECT MIN(asof_us) FROM ticks").fetchone()[0], micros(T))

    def test_time_validation(self):
        self.assertEqual(micros("2026-01-02T08:00:00+08:00"), micros(T))
        self.assertEqual(micros("2026-01-02T00:00:00.5Z"), micros(T + timedelta(milliseconds=500)))
        self.assertEqual(micros(iso(micros(T+EPS))), micros(T+EPS))
        for invalid in ("2026-01-02T00:00", "2026-01-02T00:00:00.0000001Z",
                        "20260102T000000Z", "2026-W01-5T00:00:00Z", pd.NaT):
            with self.assertRaises(ValueError):
                micros(invalid)

    def test_audit_and_corruption(self):
        self.assertEqual(audit(self.db)["mismatches"], 0)
        with self.db:
            self.db.execute("UPDATE snapshots SET value=NULL WHERE name='peak' AND account_id=?", (A,))
            self.db.execute("UPDATE snapshots SET value=99 WHERE name='total' AND account_id=?", (B,))
            self.db.execute("DELETE FROM snapshots WHERE name='count' AND version=2 AND account_id=?", (B,))
        report = audit(self.db)
        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(report["mismatches"], 6)
        self.assertAlmostEqual(report["null_rate"], 4/20)
        self.assertEqual({r["reason"] for r in report["differences"]}, {"missing", "null", "different"})
        with self.assertRaises(ValueError):
            lookup(self.db, B, T)
        with workspace_temp() as tmp:
            write_report(report, tmp)
            payload = json.loads((Path(tmp)/"quality.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["mismatches"], 6)
            self.assertTrue(all(r["stored"] is None or type(r["stored"]) is int
                                for r in report["differences"]))
        with self.db:
            self.db.execute("UPDATE snapshots SET value=1.5 WHERE name='incoming' AND account_id=?", (A,))
            self.db.execute("UPDATE snapshots SET value='bad' WHERE name='incoming' AND account_id=?", (B,))
        corrupt_report = audit(self.db)
        with workspace_temp() as tmp:
            write_report(corrupt_report, tmp)
            corrupt_json = json.loads((Path(tmp)/"quality.json").read_text(encoding="utf-8"))
            stored_vals = {r["stored"] for r in corrupt_json["differences"] if r["feature"] == "incoming@v1"}
            self.assertEqual(stored_vals, {1.5, "bad"})

    def test_missing_entire_grid(self):
        self.db.execute("DELETE FROM snapshots")
        self.assertEqual(audit(self.db)["null_rate"], 1)

    def test_reader(self):
        with workspace_temp() as tmp:
            path = Path(tmp) / "example.sqlite3"
            target = sqlite3.connect(path)
            self.db.backup(target)
            target.close()
            with reader(path) as db:
                self.assertEqual(lookup(db, A, T), lookup(self.db, A, T))
                with self.assertRaises(sqlite3.OperationalError):
                    db.execute("DELETE FROM snapshots")


class ValidationTest(unittest.TestCase):
    def test_rejected_input(self):
        for change in ("units", "event_id", "account_id", "available_at", "duplicate"):
            with self.subTest(change=change):
                frames = fixture()
                src = frames["withdrawals"]
                if change == "duplicate":
                    src.loc[1, "event_id"] = src.loc[0, "event_id"]
                elif change == "available_at":
                    src.loc[0, change] = T-2*HOUR
                else:
                    src.loc[0, change] = {"units": 0, "event_id": "", "account_id": "SIM-X"}[change]
                db = sqlite3.connect(":memory:")
                self.addCleanup(db.close)
                with self.assertRaises((ValueError, sqlite3.IntegrityError)):
                    initialize(db, [A], frames)
                self.assertFalse(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall())

    def test_registry(self):
        for args in (("x", "deposits", -1, "sum"), ("x", "bad;drop", 60, "sum"),
                     ("x", "withdrawals", 60, "avg")):
            with self.assertRaises(ValueError):
                Feature(*args)
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        with self.assertRaises(sqlite3.IntegrityError):
            initialize(db, [A], fixture(), [DEFS[0], DEFS[0]])

    def test_shift_and_constant(self):
        same = pd.Series([0]*30)
        self.assertEqual(psi(same, same)[0], 0)
        self.assertGreater(psi(same, same+1)[0], 0.20)
        self.assertIsNone(psi(same, same.iloc[:0])[0])

    def test_seed_and_demo(self):
        accounts, frames, ticks = generate()
        self.assertTrue(frames["deposits"].equals(generate()[1]["deposits"]))
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        initialize(db, accounts, frames)
        materialize(db, ticks)
        report = audit(db)
        self.assertEqual(len(accounts), 100)
        self.assertEqual(report["snapshots"], 25)
        self.assertEqual(report["expected_cells"], 15000)
        self.assertEqual(report["mismatches"], 0)
        self.assertEqual(report["null_rate"], 0)
        self.assertTrue(any(m["drift"] and m["feature"] == "withdraw_count_1h@v1"
                            for m in report["features"]))

    def test_launcher_bounds_and_venv_isolation(self):
        for py in ((3, 10), (3, 11), (3, 12)):
            self.assertTrue(launcher.deps_ready("2.2.0", "1.26.0", py))
            self.assertFalse(launcher.deps_ready("2.1.4", "1.26.0", py))
            self.assertFalse(launcher.deps_ready("2.2.3", "1.25.2", py))
        self.assertFalse(launcher.deps_ready("2.2.2", "2.1.0", (3, 13)))
        self.assertFalse(launcher.deps_ready("2.2.3rc1", "2.1.0", (3, 13)))
        self.assertFalse(launcher.deps_ready("2.2.3", "2.0.2", (3, 13)))
        self.assertTrue(launcher.deps_ready("2.2.3", "2.1.0", (3, 13)))
        self.assertTrue(launcher.deps_ready("3.0.3", "2.4.6", (3, 13)))
        self.assertFalse(launcher.deps_ready("4.0.0rc1", "2.2.0", (3, 12)))
        self.assertFalse(launcher.deps_ready("2.3.3", "3.0.0rc1", (3, 12)))
        root = Path("/tmp/demo")
        self.assertNotEqual(launcher.venv_dir(root, (3, 10)), launcher.venv_dir(root, (3, 13)))
        self.assertEqual(launcher.venv_dir(root, (3, 13)).name, "py313")


class GeneralizedTest(unittest.TestCase):
    def test_declarations_and_exact_decimals(self):
        amount = ColumnSpec("amount", "decimal", 2, "-10.00", "10.00")
        self.assertEqual(amount.parse("001.20"), 120)
        self.assertEqual(amount.parse(Decimal("-1.25")), -125)
        for invalid in (1.2, True, "1.234", "1.230", "NaN"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                amount.parse(invalid)
        with self.assertRaises(OverflowError):
            ColumnSpec("huge").parse(2**63)
        for name in ("Bad", "x;drop", "x y", "1thing"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                ColumnSpec(name)
        with self.assertRaises(ValueError):
            ColumnSpec("account_id")
        with self.assertRaises(ValueError):
            TableSpec("events", (ColumnSpec("amount"), ColumnSpec("amount")))
        self.assertEqual(Feature("old", "withdrawals", 60, "sum").measure, None)
        self.assertEqual(FUNDS_DATASET.table("withdrawals").column("units").max_value, 10**12)
        with self.assertRaises(ValueError):
            FilterSpec("amount", "in", [])
        probe = subprocess.run(
            [sys.executable, "-c",
             "from platform_lite import ColumnSpec, initialize, audit; "
             "from importlib.resources import files; "
             "assert files('platform_lite').joinpath('quality.html').read_text(encoding='utf-8')"],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(probe.returncode, 0, probe.stderr)

    def _custom(self):
        table = TableSpec("orders", (ColumnSpec("amount", "decimal", 2),
                                     ColumnSpec("kind", "text")),
                          "customer_id", "order_id", "occurred_at", "visible_at")
        dataset = DatasetSpec((table,), "customer_id")
        rows = [("O-1", "001", T-EPS, T-EPS, "1.20", "sale"),
                ("O-2", "001", T-EPS, T-EPS, "2.30", "refund"),
                ("O-3", "001", T-EPS, T+EPS, "9.99", "sale")]
        frame = pd.DataFrame(rows, columns=["order_id", "customer_id", "occurred_at",
                                             "visible_at", "amount", "kind"])
        features = (
            Feature("total", "orders", 3600, "sum", measure="amount"),
            Feature("top", "orders", 3600, "max", measure="amount", empty_value=None),
            Feature("bottom", "orders", 3600, "min", measure="amount", empty_value=None),
            Feature("types", "orders", 3600, "count_distinct", measure="kind"),
            Feature("sales", "orders", 3600, "sum", measure="amount",
                    filters=(FilterSpec("kind", "eq", "sale"),)),
            Feature("not_sales", "orders", 3600, "count",
                    filters=(FilterSpec("kind", "ne", "sale"),)),
            Feature("included", "orders", 3600, "count",
                    filters=(FilterSpec("kind", "in", ("sale", "refund")),)),
            Feature("empty", "orders", 3600, "min", measure="amount",
                    filters=(FilterSpec("kind", "eq", "unknown"),), empty_value=None),
        )
        return dataset, {"orders": frame}, features

    def test_custom_aggregations_filters_and_nulls(self):
        dataset, frames, features = self._custom()
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        initialize(db, ["001", "002"], frames, features, dataset)
        materialize(db, [T])
        values = lookup(db, "001", T)["features"]
        self.assertEqual(values["total@v1"], 350)
        self.assertEqual(values["top@v1"], 230)
        self.assertEqual(values["bottom@v1"], 120)
        self.assertEqual(values["types@v1"], 2)
        self.assertEqual(values["sales@v1"], 120)
        self.assertEqual(values["not_sales@v1"], 1)
        self.assertEqual(values["included@v1"], 2)
        self.assertIsNone(values["empty@v1"])
        self.assertEqual(lookup(db, "002", T, True)["features"]["top@v1"], None)
        self.assertEqual(lookup(db, "001", T)["scales"]["total@v1"], 2)
        self.assertEqual(audit(db)["mismatches"], 0)
        with db:
            db.execute("UPDATE snapshots SET value=NULL WHERE name='total' AND account_id='002'")
        self.assertTrue(any(item["reason"] == "null" for item in audit(db)["differences"]))
        with self.assertRaises(ValueError):
            lookup(db, "002", T)

    def test_invalid_filters_and_sum_overflow(self):
        dataset, frames, features = self._custom()
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        bad = Feature("bad", "orders", 60, "count",
                      filters=(FilterSpec("absent", "eq", "x"),))
        with self.assertRaises(ValueError):
            initialize(db, ["001"], frames, (bad,), dataset)
        bad_text_min = Feature("bad_min", "orders", 60, "min", measure="kind")
        with self.assertRaises(ValueError):
            initialize(db, ["001"], frames, (bad_text_min,), dataset)
        large = DatasetSpec((TableSpec("events", (ColumnSpec("value"),)),))
        values = pd.DataFrame([("1", "A", T-EPS, T-EPS, 2**62),
                               ("2", "A", T-EPS, T-EPS, 2**62)],
                              columns=["event_id", "account_id", "event_time",
                                       "available_at", "value"])
        initialize(db, ["A"], {"events": values},
                   (Feature("total", "events", 60, "sum", measure="value"),), large)
        with self.assertRaises(OverflowError):
            materialize(db, [T])
        self.assertEqual(db.execute("SELECT COUNT(*) FROM ticks").fetchone()[0], 0)

    def test_build_roundtrip_rollback_and_special_paths(self):
        with workspace_temp() as tmp:
            root = Path(tmp)
            source = root / "source"
            source.mkdir()
            (source / "entities.csv").write_text("customer_id\n001\n002\n", encoding="utf-8")
            (source / "orders.csv").write_text(
                "order_id,customer_id,occurred_at,visible_at,amount,kind\n"
                "O-1,001,2026-01-01T23:59:59Z,2026-01-01T23:59:59Z,1.20,sale\n",
                encoding="utf-8")
            (source / "extra.jsonl").write_text(
                json.dumps({"event_id": "X-1", "account_id": "002",
                            "event_time": "2026-01-01T23:59:59Z",
                            "available_at": "2026-01-01T23:59:59Z",
                            "kind": "view"}) + "\n", encoding="utf-8")
            config = {
                "entity_key": "customer_id",
                "cohort": {"path": "entities.csv", "column": "customer_id"},
                "tables": [
                    {"name": "orders", "path": "orders.csv", "entity_column": "customer_id",
                     "event_id_column": "order_id", "event_time_column": "occurred_at",
                     "available_at_column": "visible_at",
                     "columns": [{"name": "amount", "kind": "decimal", "scale": 2},
                                 {"name": "kind", "kind": "text"}]},
                    {"name": "views", "path": "extra.jsonl",
                     "columns": [{"name": "kind", "kind": "text"}]}
                ],
                "features": [
                    {"name": "total", "table": "orders", "window_s": 3600,
                     "agg": "sum", "measure": "amount"},
                    {"name": "views", "table": "views", "window_s": 3600, "agg": "count"}
                ],
                "cutoffs": ["2026-01-02T00:00:00Z"]
            }
            config_path = source / "dataset.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            out = root / "space 日本語"
            def command(*args, encoding=None):
                env = dict(os.environ)
                if encoding:
                    env["PYTHONIOENCODING"] = encoding
                return subprocess.run(
                    [sys.executable, "-c",
                     "from platform_lite.cli import main; raise SystemExit(main())",
                     *map(str, args)], cwd=ROOT, env=env, capture_output=True, text=True)
            for _ in range(2):
                built = command("build", "--config", config_path, "--out", out,
                                encoding="cp1252:strict")
                self.assertEqual(built.returncode, 0, built.stderr)
            query = command("query", "001", "2026-01-02T00:00:00Z", "--out", out)
            self.assertEqual(query.returncode, 0, query.stderr)
            self.assertEqual(json.loads(query.stdout)["features"]["total@v1"], 120)
            self.assertEqual(command("backfill", "2026-01-02T00:10:00Z",
                                     "--out", out).returncode, 0)
            self.assertEqual(command("audit", "--out", out).returncode, 0)
            (source / "empty.jsonl").write_text("", encoding="utf-8")
            empty_cfg = dict(config, tables=[config["tables"][0],
                                             {"name": "views", "path": "empty.jsonl",
                                              "columns": [{"name": "kind", "kind": "text"}]}])
            empty_cfg_path = source / "empty_dataset.json"
            empty_cfg_path.write_text(json.dumps(empty_cfg), encoding="utf-8")
            empty_out = root / "empty-jsonl-out"
            self.assertEqual(command("build", "--config", empty_cfg_path,
                                     "--out", empty_out).returncode, 0)
            with reader(out / "features.sqlite3") as db:
                self.assertEqual(lookup(db, "001", T)["features"]["total@v1"], 120)
                self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "delete")
            before = (out / "features.sqlite3").read_bytes()
            config["features"][0]["filters"] = [{"column": "absent", "op": "eq", "value": "x"}]
            config_path.write_text(json.dumps(config), encoding="utf-8")
            self.assertEqual(command("build", "--config", config_path,
                                     "--out", out).returncode, 2)
            self.assertEqual((out / "features.sqlite3").read_bytes(), before)
            del config["features"][0]["filters"]
            original_csv = (source / "orders.csv").read_text(encoding="utf-8")
            invalid_rows = (
                "O-1,999,2026-01-01T23:59:59Z,2026-01-01T23:59:59Z,1.20,sale\n",
                "O-1,001,2026-01-01T23:59:59Z,2026-01-01T23:59:59Z,2.30,sale\n",
                "O-2,001,2026-01-01T23:59:59Z,2026-01-01T23:59:58Z,1.20,sale\n",
                "O-2,001,2026-01-01T23:59:59Z,2026-01-01T23:59:59Z,1.234,sale\n",
            )
            for row in invalid_rows:
                with self.subTest(row=row):
                    (source / "orders.csv").write_text(original_csv + row, encoding="utf-8")
                    config_path.write_text(json.dumps(config), encoding="utf-8")
                    self.assertEqual(command("build", "--config", config_path,
                                             "--out", out).returncode, 2)
                    self.assertEqual((out / "features.sqlite3").read_bytes(), before)
            (source / "orders.jsonl").write_text(json.dumps({
                "order_id": "O-1", "customer_id": "001",
                "occurred_at": "2026-01-01T23:59:59Z",
                "visible_at": "2026-01-01T23:59:59Z",
                "amount": 1.2, "kind": "sale"}) + "\n", encoding="utf-8")
            config["tables"][0]["path"] = "orders.jsonl"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            self.assertEqual(command("build", "--config", config_path,
                                     "--out", out).returncode, 2)
            self.assertEqual((out / "features.sqlite3").read_bytes(), before)
