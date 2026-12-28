"""SQLite snapshot store. All timestamps on disk are UTC microseconds."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from numbers import Integral
from pathlib import Path
import re
import sqlite3

import pandas as pd
from .definitions import AGGS, FEATURES, TABLES, Feature
from .synthetic import COLUMNS

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
US = 1_000_000
ISO_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?)"
    r"(?:\.(\d+))?(Z|[+-]\d{2}:\d{2}(?::\d{2})?)$"
)


def micros(value):
    if isinstance(value, str):
        # pd.Timestamp may silently truncate very long fractions.
        if re.search(r"[.,]\d{7,}", value):
            raise ValueError("timestamps support at most 6 fractional digits")
        match = ISO_RE.fullmatch(value)
        if not match:
            raise ValueError("expected extended ISO 8601 timestamp with UTC offset")
        date_part, time_part, frac, tz_part = match.groups()
        if len(time_part) == 5:
            time_part += ":00"
        frac_part = f".{frac.ljust(6, '0')}" if frac else ""
        tz_norm = "+00:00" if tz_part == "Z" else tz_part
        value = datetime.fromisoformat(f"{date_part}T{time_part}{frac_part}{tz_norm}")
    if not isinstance(value, datetime) or pd.isna(value) or value.utcoffset() is None:
        raise ValueError("expected ISO 8601 timestamp with UTC offset")
    if getattr(value, "nanosecond", 0):
        raise ValueError("sub-microsecond timestamp")
    elapsed = value.astimezone(timezone.utc) - EPOCH
    return (elapsed.days * 86400 + elapsed.seconds) * US + elapsed.microseconds


def iso(t):
    return (EPOCH + timedelta(microseconds=int(t))).isoformat().replace("+00:00", "Z")


@contextmanager
def reader(path):
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        db.execute("BEGIN")  # consistent read across all SELECTs
        yield db
    finally:
        db.close()


def identifier(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("empty or non-string identifier")
    return value


def normalize(frame):
    if not frame.columns.is_unique or not set(COLUMNS).issubset(frame.columns):
        raise ValueError(f"expected {COLUMNS}")
    for eid, account, event, available, units in frame[COLUMNS].itertuples(index=False, name=None):
        at, known = micros(event), micros(available)
        if known < at:
            raise ValueError("available_at precedes event_time")
        if isinstance(units, bool) or not isinstance(units, Integral) or not 0 < units <= 10**12:
            raise ValueError("units must be positive integer synthetic units <= 10^12")
        yield identifier(eid), identifier(account), at, known, int(units)


def initialize(db, accounts, frames, features=FEATURES):
    """Create a new dataset. Fails on duplicate IDs, duplicate versions or unknown accounts."""
    features, accounts = tuple(features), tuple(accounts)
    if not features or not accounts or set(frames) != set(TABLES):
        raise ValueError("need definitions, a known cohort and both source tables")
    db.execute("PRAGMA foreign_keys = ON")
    with db:
        db.execute("BEGIN")
        db.execute("CREATE TABLE accounts(account_id TEXT PRIMARY KEY NOT NULL)")
        db.executemany("INSERT INTO accounts VALUES (?)", [(identifier(a),) for a in accounts])
        for table in TABLES:
            db.execute(f"""CREATE TABLE {table}(
                event_id TEXT NOT NULL PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts,
                event_us INTEGER NOT NULL, known_us INTEGER NOT NULL CHECK(known_us >= event_us),
                units INTEGER NOT NULL CHECK(units > 0))""")
            db.executemany(f"INSERT INTO {table} VALUES (?,?,?,?,?)", normalize(frames[table]))
            db.execute(f"CREATE INDEX idx_{table} ON {table}(account_id,event_us,known_us)")
        db.execute("""CREATE TABLE definitions(name TEXT, source TEXT NOT NULL,
            window_s INTEGER NOT NULL, agg TEXT NOT NULL, version INTEGER,
            PRIMARY KEY(name,version)) WITHOUT ROWID""")
        db.executemany("INSERT INTO definitions VALUES (?,?,?,?,?)",
                       [(f.name, f.table, f.window_s, f.agg, f.version) for f in features])
        db.execute("CREATE TABLE ticks(asof_us INTEGER PRIMARY KEY)")
        db.execute("""CREATE TABLE snapshots(
            account_id TEXT REFERENCES accounts, asof_us INTEGER REFERENCES ticks,
            name TEXT, version INTEGER, value INTEGER,
            PRIMARY KEY(account_id,asof_us,name,version),
            FOREIGN KEY(name,version) REFERENCES definitions(name,version)
            ) WITHOUT ROWID""")
        db.execute("CREATE INDEX snapshots_time ON snapshots(asof_us)")


def registry(db):
    return tuple(Feature(*row) for row in db.execute(
        "SELECT name,source,window_s,agg,version FROM definitions ORDER BY name,version"))


def aggregate_sql(f, single=False):
    # Identifiers/operators come exclusively from the validated registry.
    # Keep predicates inside LEFT JOIN so empty windows still have a row.
    return f"""SELECT a.account_id, :t, :name, :version, COALESCE({AGGS[f.agg]},0)
        FROM accounts a LEFT JOIN {f.table} e
        ON e.account_id = a.account_id
        AND e.event_us >= :lo AND e.event_us < :t AND e.known_us <= :t
        {"WHERE a.account_id = :account" if single else ""}
        GROUP BY a.account_id"""


def params(f, t):
    return dict(t=t, lo=t-f.window_s*US, name=f.name, version=f.version)


def materialize(db, times):
    ticks = sorted({micros(t) for t in times})
    if not ticks:
        raise ValueError("no cutoffs")
    db.execute("PRAGMA foreign_keys = ON")
    with db:
        db.execute("BEGIN IMMEDIATE")
        definitions = registry(db)
        for t in ticks:
            db.execute("INSERT OR IGNORE INTO ticks VALUES (?)", (t,))
            db.execute("DELETE FROM snapshots WHERE asof_us=?", (t,))
            for f in definitions:
                db.execute("INSERT INTO snapshots " + aggregate_sql(f), params(f, t))


def lookup(db, account, when, exact=False):
    t = micros(when)
    if db.execute("SELECT 1 FROM accounts WHERE account_id=?", (account,)).fetchone() is None:
        raise LookupError("unknown account")
    definitions = registry(db)
    if exact:
        actual = t
        values = {f.key: db.execute(aggregate_sql(f, True),
                                    dict(params(f, t), account=account)).fetchone()[4]
                  for f in definitions}
    else:
        actual = db.execute("SELECT MAX(asof_us) FROM ticks WHERE asof_us<=?", (t,)).fetchone()[0]
        if actual is None:
            raise LookupError("no snapshot at or before the requested time")
        rows = db.execute("""SELECT name,version,value FROM snapshots
            WHERE account_id=? AND asof_us=? ORDER BY name,version""", (account, actual))
        values = {f"{name}@v{v}": value for name, v, value in rows}
        if set(values) != {f.key for f in definitions} or None in values.values():
            raise ValueError("incomplete snapshot; run audit")
    return dict(account_id=account, requested_at=iso(t), as_of=iso(actual),
                mode="exact" if exact else "snapshot", age_seconds=(t-actual)/US, features=values)
