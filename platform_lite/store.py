"""SQLite snapshot store. All timestamps on disk are UTC microseconds."""
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sqlite3

import pandas as pd
from .definitions import (ColumnSpec, DatasetSpec, FEATURES, FUNDS_DATASET,
                          Feature, FilterSpec, TableSpec, int64)

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
US = 1_000_000
ISO_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?)"
    r"(?:\.(\d+))?(Z|[+-]\d{2}:\d{2}(?::\d{2})?)$"
)


def micros(value):
    if isinstance(value, str):
        if re.search(r"[.,]\d{7,}", value):
            raise ValueError("timestamps support at most 6 fractional digits")
        match = ISO_RE.fullmatch(value)
        if not match:
            raise ValueError("expected extended ISO 8601 timestamp with UTC offset")
        date_part, time_part, frac, tz_part = match.groups()
        if len(time_part) == 5:
            time_part += ":00"
        frac_part = f".{frac.ljust(6, '0')}" if frac else ""
        value = datetime.fromisoformat(
            f"{date_part}T{time_part}{frac_part}{'+00:00' if tz_part == 'Z' else tz_part}")
    if not isinstance(value, datetime) or pd.isna(value) or value.utcoffset() is None:
        raise ValueError("expected ISO 8601 timestamp with UTC offset")
    if getattr(value, "nanosecond", 0):
        raise ValueError("sub-microsecond timestamp")
    elapsed = value.astimezone(timezone.utc) - EPOCH
    return int64((elapsed.days * 86400 + elapsed.seconds) * US + elapsed.microseconds)


def iso(t):
    return (EPOCH + timedelta(microseconds=int(t))).isoformat().replace("+00:00", "Z")


@contextmanager
def reader(path):
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        db.execute("BEGIN")
        yield db
    finally:
        db.close()


def identifier(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("empty or non-string identifier")
    return value


def _validate_feature(feature, dataset):
    if not isinstance(feature, Feature):
        raise ValueError("expected Feature")
    table = dataset.table(feature.table)
    if table is None:
        raise ValueError("unknown source table")
    measure = feature.measure or ("units" if table.column("units") else None)
    if feature.agg != "count" and measure is None:
        raise ValueError("aggregation requires measure")
    column = table.column(measure) if measure else None
    if measure and column is None:
        raise ValueError("undeclared measure column")
    if feature.agg in ("sum", "min", "max") and column.kind == "text":
        raise ValueError("numeric measure required for sum, min, and max")
    for predicate in feature.filters:
        col = table.column(predicate.column)
        if col is None:
            raise ValueError("undeclared filter column")
        for value in (predicate.value if predicate.op == "in" else (predicate.value,)):
            col.parse(value)
    return table, measure, column.scale if column and feature.agg in ("sum", "min", "max") else 0


def _normalize(frame, table):
    source = (table.event_id_column, table.entity_column,
              table.event_time_column, table.available_at_column)
    names = source + tuple(col.name for col in table.columns)
    if not isinstance(frame, pd.DataFrame) or not frame.columns.is_unique or not set(names).issubset(frame.columns):
        raise ValueError(f"expected columns {names}")
    for row in frame.loc[:, list(names)].itertuples(index=False, name=None):
        event_id, account, event_time, available = row[:4]
        at, known = micros(event_time), micros(available)
        if known < at:
            raise ValueError("available_at precedes event_time")
        try:
            values = tuple(col.parse(value) for col, value in zip(table.columns, row[4:]))
        except ValueError as error:
            if table.name in ("deposits", "withdrawals") and table.column("units"):
                raise ValueError("units must be positive integer synthetic units <= 10^12") from error
            raise
        yield (identifier(event_id), identifier(account), at, known, *values)


def initialize(db, accounts, frames, features=FEATURES, dataset: DatasetSpec = FUNDS_DATASET):
    """Create a new dataset, rejecting malformed rows in one transaction."""
    features, accounts = tuple(features), tuple(accounts)
    if not isinstance(dataset, DatasetSpec) or not features or not accounts or set(frames) != {t.name for t in dataset.tables}:
        raise ValueError("need definitions, a known cohort and all source tables")
    resolved = [_validate_feature(f, dataset) for f in features]
    if len({f.key for f in features}) != len(features):
        raise sqlite3.IntegrityError("duplicate feature version")
    db.execute("PRAGMA foreign_keys = ON")
    with db:
        db.execute("BEGIN")
        db.execute("CREATE TABLE accounts(account_id TEXT PRIMARY KEY NOT NULL)")
        db.executemany("INSERT INTO accounts VALUES (?)", [(identifier(a),) for a in accounts])
        for table in dataset.tables:
            columns = ", ".join(f'"{col.name}" {"TEXT" if col.kind == "text" else "INTEGER"} NOT NULL'
                                for col in table.columns)
            db.execute(f"""CREATE TABLE "{table.name}"(
                event_id TEXT NOT NULL PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts,
                event_us INTEGER NOT NULL, known_us INTEGER NOT NULL CHECK(known_us >= event_us)
                {', ' + columns if columns else ''})""")
            placeholders = ",".join("?" for _ in range(4 + len(table.columns)))
            db.executemany(f'INSERT INTO "{table.name}" VALUES ({placeholders})', _normalize(frames[table.name], table))
            db.execute(f'CREATE INDEX "idx_{table.name}" ON "{table.name}"(account_id,event_us,known_us)')
        db.execute("CREATE TABLE dataset_meta(spec_json TEXT NOT NULL)")
        db.execute("INSERT INTO dataset_meta VALUES (?)", (
            json.dumps(asdict(dataset), ensure_ascii=False, default=str),))
        db.execute("""CREATE TABLE definitions(
            name TEXT, source TEXT NOT NULL, window_s INTEGER NOT NULL,
            agg TEXT NOT NULL, version INTEGER, measure TEXT, filters_json TEXT NOT NULL,
            empty_value INTEGER, scale INTEGER NOT NULL,
            PRIMARY KEY(name,version)) WITHOUT ROWID""")
        for feature, (_, measure, scale) in zip(features, resolved):
            filters = [asdict(item) for item in feature.filters]
            db.execute("INSERT INTO definitions VALUES (?,?,?,?,?,?,?,?,?)",
                       (feature.name, feature.table, feature.window_s, feature.agg,
                        feature.version, measure, json.dumps(filters, default=str),
                        feature.empty_value, scale))
        db.execute("CREATE TABLE ticks(asof_us INTEGER PRIMARY KEY)")
        db.execute("""CREATE TABLE snapshots(
            account_id TEXT REFERENCES accounts, asof_us INTEGER REFERENCES ticks,
            name TEXT, version INTEGER, value,
            PRIMARY KEY(account_id,asof_us,name,version),
            FOREIGN KEY(name,version) REFERENCES definitions(name,version)
            ) WITHOUT ROWID""")
        db.execute("CREATE INDEX snapshots_time ON snapshots(asof_us)")


def dataset_registry(db):
    raw = json.loads(db.execute("SELECT spec_json FROM dataset_meta").fetchone()[0])
    return DatasetSpec(tuple(TableSpec(
        item["name"], tuple(ColumnSpec(**col) for col in item["columns"]),
        item["entity_column"], item["event_id_column"],
        item["event_time_column"], item["available_at_column"])
        for item in raw["tables"]), raw["entity_key"])


def registry(db):
    return tuple(Feature(name, source, window, agg, version, measure=measure,
                         filters=tuple(FilterSpec(**f) for f in json.loads(filters)),
                         empty_value=empty)
                 for name, source, window, agg, version, measure, filters, empty, _ in db.execute(
                     "SELECT name,source,window_s,agg,version,measure,filters_json,empty_value,scale "
                     "FROM definitions ORDER BY name,version"))


def _query(feature, dataset, t, single=False):
    table, measure, _ = _validate_feature(feature, dataset)
    field = f'e."{measure}"' if measure else "e.event_id"
    expressions = {"count": "COUNT(e.event_id)", "sum": f"SUM({field})",
                   "min": f"MIN({field})", "max": f"MAX({field})",
                   "count_distinct": f"COUNT(DISTINCT {field})"}
    expression = expressions[feature.agg]
    if feature.empty_value is not None and feature.agg in ("sum", "min", "max"):
        expression = f"COALESCE({expression},0)"
    filters = []
    bindings = {"t": t, "lo": int64(t - feature.window_s * US),
                "name": feature.name, "version": feature.version}
    for i, predicate in enumerate(feature.filters):
        col = table.column(predicate.column)
        raw_values = predicate.value if predicate.op == "in" else (predicate.value,)
        keys = []
        for j, value in enumerate(raw_values):
            key = f"f{i}_{j}"
            bindings[key] = col.parse(value)
            keys.append(":" + key)
        op = {"eq": "=", "ne": "<>", "in": "IN"}[predicate.op]
        rhs = "(" + ",".join(keys) + ")" if predicate.op == "in" else keys[0]
        filters.append(f'AND e."{col.name}" {op} {rhs}')
    if single:
        bindings["account"] = single
    sql = f"""SELECT a.account_id, :t, :name, :version, {expression}
        FROM accounts a LEFT JOIN "{table.name}" e
        ON e.account_id = a.account_id
        AND e.event_us >= :lo AND e.event_us < :t AND e.known_us <= :t
        {' '.join(filters)}
        {'WHERE a.account_id = :account' if single else ''}
        GROUP BY a.account_id"""
    return sql, bindings


def _execute(db, sql, bindings):
    try:
        return db.execute(sql, bindings)
    except sqlite3.OperationalError as error:
        if "integer overflow" in str(error).lower():
            raise OverflowError("signed 64-bit SUM overflow") from error
        raise


def materialize(db, times):
    ticks = sorted({micros(t) for t in times})
    if not ticks:
        raise ValueError("no cutoffs")
    db.execute("PRAGMA foreign_keys = ON")
    with db:
        db.execute("BEGIN IMMEDIATE")
        definitions, dataset = registry(db), dataset_registry(db)
        for t in ticks:
            db.execute("INSERT OR IGNORE INTO ticks VALUES (?)", (t,))
            db.execute("DELETE FROM snapshots WHERE asof_us=?", (t,))
            for feature in definitions:
                sql, bindings = _query(feature, dataset, t)
                _execute(db, "INSERT INTO snapshots " + sql, bindings)


def lookup(db, account, when, exact=False):
    t = micros(when)
    if db.execute("SELECT 1 FROM accounts WHERE account_id=?", (account,)).fetchone() is None:
        raise LookupError("unknown account")
    definitions = registry(db)
    if exact:
        actual = t
        dataset = dataset_registry(db)
        values = {}
        for feature in definitions:
            sql, bindings = _query(feature, dataset, t, single=account)
            values[feature.key] = _execute(db, sql, bindings).fetchone()[4]
    else:
        actual = db.execute("SELECT MAX(asof_us) FROM ticks WHERE asof_us<=?", (t,)).fetchone()[0]
        if actual is None:
            raise LookupError("no snapshot at or before the requested time")
        rows = db.execute("""SELECT name,version,value FROM snapshots
            WHERE account_id=? AND asof_us=? ORDER BY name,version""", (account, actual))
        values = {f"{name}@v{version}": value for name, version, value in rows}
    if set(values) != {f.key for f in definitions} or any(
            values[f.key] is None and f.empty_value is not None for f in definitions):
        raise ValueError("incomplete snapshot; run audit")
    result = dict(account_id=account, requested_at=iso(t), as_of=iso(actual),
                  mode="exact" if exact else "snapshot",
                  age_seconds=(t - actual) / US, features=values)
    scales = {f"{name}@v{version}": scale for name, version, scale in db.execute(
        "SELECT name,version,scale FROM definitions WHERE scale > 0")}
    if scales:
        result["scales"] = scales
    return result
