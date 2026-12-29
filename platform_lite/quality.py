"""Independent pandas reference and snapshot quality gates."""
from html import escape
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .definitions import FUNDS_DATASET, int64
from .store import dataset_registry, iso, registry

KEYS = ["account_id", "asof_us", "name", "version"]
PSI_THRESHOLD = 0.20


def _json_scalar(value):
    if value is None or pd.isna(value):
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        return float(value)
    return value if isinstance(value, str) else str(value)


def reference(db):
    """Independently filter event frames and aggregate with exact Python values."""
    cohort = [x[0] for x in db.execute("SELECT account_id FROM accounts ORDER BY 1")]
    times = [x[0] for x in db.execute("SELECT asof_us FROM ticks ORDER BY 1")]
    if not times:
        raise ValueError("no snapshots to audit")
    dataset = dataset_registry(db)
    frames = {table.name: pd.read_sql_query(f'SELECT * FROM "{table.name}"', db)
              for table in dataset.tables}
    specs = registry(db)
    records = []
    for t in times:
        for f in specs:
            table = dataset.table(f.table)
            events = frames[table.name]
            age = t - events["event_us"]
            selected = events.loc[(events["known_us"] <= t) & (age > 0)
                                  & (age <= f.window_s * 1_000_000)]
            for predicate in f.filters:
                column = table.column(predicate.column)
                values = predicate.value if predicate.op == "in" else (predicate.value,)
                parsed = [column.parse(v) for v in values]
                if predicate.op == "eq":
                    selected = selected.loc[selected[predicate.column].eq(parsed[0])]
                elif predicate.op == "ne":
                    selected = selected.loc[selected[predicate.column].ne(parsed[0])]
                else:
                    selected = selected.loc[selected[predicate.column].isin(parsed)]
            measure = f.measure or ("units" if table.column("units") else None)
            for account in cohort:
                rows = selected.loc[selected["account_id"] == account]
                values = rows[measure].tolist() if measure else []
                if f.agg == "count":
                    value = len(rows)
                elif f.agg == "count_distinct":
                    value = len(set(values))
                elif not values:
                    value = f.empty_value
                elif f.agg == "sum":
                    value = int64(sum(int(v) for v in values))
                elif f.agg == "min":
                    value = min(values)
                else:
                    value = max(values)
                records.append((account, t, f.name, f.version, value))
    result = pd.DataFrame.from_records([row[:4] for row in records], columns=KEYS)
    result["expected"] = pd.Series([row[4] for row in records], dtype=object)
    return result, times


def psi(base, now):
    """Fixed baseline thresholds; one extra overflow bin even for constant samples."""
    a = pd.to_numeric(base, errors="coerce").dropna().to_numpy(dtype=float)
    b = pd.to_numeric(now, errors="coerce").dropna().to_numpy(dtype=float)
    if not len(a) or not len(b):
        return None, []
    cuts = np.unique(np.quantile(a, np.arange(1, 11) / 10))

    def proportions(values):
        bins = np.searchsorted(cuts, values, side="left")
        counts = np.bincount(bins, minlength=len(cuts)+1) + 0.5
        return counts / counts.sum()

    p, q = proportions(a), proportions(b)
    return float(np.sum((q-p)*np.log(q/p))), cuts.tolist()


def audit(db):
    expected, ticks = reference(db)
    rows = db.execute("SELECT account_id, asof_us, name, version, value FROM snapshots").fetchall()
    actual = {tuple(row[:4]): row[4] for row in rows}
    expected_values = {tuple(row[:4]): row[4] for row in expected.itertuples(index=False, name=None)}
    nullable = {f.key: f.empty_value is None for f in registry(db)}
    failures = []
    for key in sorted(set(expected_values) | set(actual)):
        exp = expected_values.get(key)
        value = actual.get(key)
        feature_key = f"{key[2]}@v{key[3]}"
        if key not in actual:
            reason = "missing"
        elif key not in expected_values:
            reason = "unexpected"
        elif value is None:
            reason = None if exp is None and nullable[feature_key] else "null"
        elif type(value) is not type(exp) or value != exp:
            reason = "different"
        else:
            reason = None
        if reason:
            failures.append((key, exp, value, reason))
    examples = []
    for key, exp, value, reason in failures[:12]:
        examples.append(dict(account=key[0], as_of=iso(key[1]),
                             feature=f"{key[2]}@v{key[3]}", reason=reason,
                             expected=_json_scalar(exp), stored=_json_scalar(value)))
    metrics = []
    for (name, version), part in expected.groupby(["name", "version"], sort=True):
        keys = [tuple(row[:4]) for row in part.itertuples(index=False, name=None)]
        first = pd.Series([actual.get(key) for key in keys if key[1] == ticks[0]])
        last = pd.Series([actual.get(key) for key in keys if key[1] == ticks[-1]])
        score, cuts = psi(first, last) if len(ticks) > 1 else (None, [])
        values = [actual.get(key) for key in keys]
        metrics.append(dict(feature=f"{name}@v{version}", cells=len(keys),
                            missing=sum(key not in actual for key in keys),
                            null_rate=sum(value is None for value in values) / len(keys),
                            psi=score, baseline_cuts=cuts, baseline_n=int(first.count()),
                            current_n=int(last.count()), drift=score is not None and score >= PSI_THRESHOLD))
    grid_values = [actual.get(key) for key in expected_values]
    return dict(status="FAIL" if failures else "PASS", synthetic=dataset_registry(db) == FUNDS_DATASET,
                baseline=iso(ticks[0]), current=iso(ticks[-1]), snapshots=len(ticks),
                expected_cells=len(expected), stored_cells=len(actual), mismatches=len(failures),
                null_rate=sum(value is None for value in grid_values) / len(grid_values),
                psi_threshold=PSI_THRESHOLD,
                drift_alerts=sum(m["drift"] for m in metrics),
                features=metrics, differences=examples)


def write_report(report, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    data = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    (directory / "quality.json").write_text(data + "\n", encoding="utf-8")
    rows = []
    for m in report["features"]:
        score = m["psi"]
        bar = min(100, (score or 0) * 100)
        label = "資料不足" if score is None else ("漂移" if m["drift"] else "穩定")
        if m["null_rate"]:
            label = "缺值"
        css = "bad" if m["null_rate"] else "warn" if m["drift"] else "ok"
        text = "—" if score is None else f"{score:.4f}"
        rows.append(f"""<tr><th>{escape(m['feature'])}</th><td>{m['missing']}</td>
            <td>{m['null_rate']:.2%}</td><td>{m['baseline_n']} / {m['current_n']}</td>
            <td><div class="scale"><i class="{css}" style="width:{bar}%"></i></div>{text}</td>
            <td><b class="{css}">{label}</b></td></tr>""")
    details = ""
    if report["differences"]:
        details = '<h2>差異樣本 · 最多 12 筆</h2><pre>' + escape(json.dumps(
            report["differences"], ensure_ascii=False, indent=2)) + '</pre>'
    template = Path(__file__).with_name("quality.html").read_text(encoding="utf-8")
    output = template.replace("{{ROWS}}", "".join(rows)).replace("{{DETAILS}}", details)
    for key, val in report.items():
        if not isinstance(val, list):
            output = output.replace("{{"+key+"}}", escape(str(val)))
    (directory / "quality.html").write_text(output, encoding="utf-8")
