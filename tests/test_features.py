from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import pandas as pd

from platform_lite.definitions import Feature
from platform_lite.quality import audit, psi, write_report
from platform_lite.store import initialize, iso, lookup, materialize, micros, reader
from platform_lite.synthetic import COLUMNS, generate

T = datetime(2026, 1, 2, tzinfo=timezone.utc)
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
        self.assertEqual(micros(iso(micros(T+EPS))), micros(T+EPS))
        for invalid in ("2026-01-02T00:00", "2026-01-02T00:00:00.0000001Z", pd.NaT):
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
        with TemporaryDirectory() as tmp:
            write_report(report, tmp)
            self.assertEqual(json.loads((Path(tmp)/"quality.json").read_text())["mismatches"], 6)

    def test_missing_entire_grid(self):
        self.db.execute("DELETE FROM snapshots")
        self.assertEqual(audit(self.db)["null_rate"], 1)

    def test_reader(self):
        with TemporaryDirectory() as tmp:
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
        for args in (("x", "deposits", -1, "sum"), ("x", "unknown", 60, "sum"),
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
        self.assertEqual(report["expected_cells"], 15000)
        self.assertEqual(report["mismatches"], 0)
        self.assertEqual(report["null_rate"], 0)
        self.assertTrue(any(m["drift"] and m["feature"] == "withdraw_count_1h@v1"
                            for m in report["features"]))
