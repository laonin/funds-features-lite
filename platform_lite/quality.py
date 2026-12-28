"""Independent pandas reference and snapshot quality gates."""
from html import escape
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .definitions import TABLES
from .store import iso, registry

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
    """Use pandas filtering/groupby, not the production SQL aggregation."""
    cohort = [x[0] for x in db.execute("SELECT account_id FROM accounts ORDER BY 1")]
    times = [x[0] for x in db.execute("SELECT asof_us FROM ticks ORDER BY 1")]
    if not times:
        raise ValueError("no snapshots to audit")
    frames = {table: pd.read_sql_query(f"SELECT * FROM {table}", db) for table in TABLES}
    specs = registry(db)
    records = []
    for t in times:
        for f in specs:
            events = frames[f.table]
            age = t - events["event_us"]
            selected = events.loc[(events["known_us"] <= t) & (age > 0)
                                  & (age <= f.window_s * 1_000_000)]
            grouped = selected.groupby("account_id")["units"]
            result = grouped.size() if f.agg == "count" else grouped.agg(f.agg)
            for account in cohort:
                records.append((account, t, f.name, f.version, int(result.get(account, 0))))
    return pd.DataFrame(records, columns=KEYS + ["expected"]), times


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
    actual = pd.DataFrame([r[:4] for r in rows], columns=KEYS)
    actual["value"] = pd.Series([r[4] for r in rows], dtype=object)
    joined = expected.merge(actual, how="outer", on=KEYS, indicator=True, validate="1:1")
    matched = [
        merge == "both" and type(val) is int and val == exp
        for merge, exp, val in zip(joined["_merge"], joined["expected"], joined["value"])
    ]
    diff = joined.loc[[not ok for ok in matched]]
    examples = []
    for _, row in diff.head(12).iterrows():
        reason = {"left_only": "missing", "right_only": "unexpected",
                  "both": "null" if pd.isna(row.value) else "different"}[row["_merge"]]
        examples.append(dict(account=row.account_id, as_of=iso(row.asof_us),
                             feature=f"{row['name']}@v{row.version}", reason=reason,
                             expected=None if pd.isna(row.expected) else int(row.expected),
                             stored=_json_scalar(row.value)))
    metrics = []
    grid = joined.loc[joined["_merge"] != "right_only"]
    for (name, version), part in grid.groupby(["name", "version"], sort=True):
        first = part.loc[part.asof_us == ticks[0], "value"]
        last = part.loc[part.asof_us == ticks[-1], "value"]
        score, cuts = psi(first, last) if len(ticks) > 1 else (None, [])
        metrics.append(dict(feature=f"{name}@v{version}", cells=len(part),
                            missing=int(part["_merge"].eq("left_only").sum()),
                            null_rate=float(part.value.isna().mean()),
                            psi=score, baseline_cuts=cuts, baseline_n=int(first.count()),
                            current_n=int(last.count()), drift=score is not None and score >= PSI_THRESHOLD))
    return dict(status="FAIL" if len(diff) else "PASS", synthetic=True,
                baseline=iso(ticks[0]), current=iso(ticks[-1]), snapshots=len(ticks),
                expected_cells=len(expected), stored_cells=len(actual), mismatches=len(diff),
                null_rate=float(grid.value.isna().mean()), psi_threshold=PSI_THRESHOLD,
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
