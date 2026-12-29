"""Load a declarative UTF-8 dataset without CSV type inference."""
import json
from pathlib import Path
import re

import pandas as pd

from .definitions import ColumnSpec, DatasetSpec, Feature, FilterSpec, TableSpec


def _records(path, kind):
    if kind == "csv":
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    if kind == "jsonl":
        rows = []
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    row = json.loads(line)
                    if not isinstance(row, dict):
                        raise ValueError("JSONL rows must be objects")
                    rows.append(row)
        return pd.DataFrame.from_records(rows)
    raise ValueError("event file must be CSV or JSONL")


def _file(root, spec):
    if not isinstance(spec, str) or not spec:
        raise ValueError("missing input path")
    path = Path(spec)
    return path if path.is_absolute() else root / path


def _kind(path, declaration):
    return declaration.get("format", path.suffix.lstrip(".").lower())


def _integer(value):
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError("integer value required")
    if isinstance(value, str):
        if re.fullmatch(r"[+-]?\d+", value) is None:
            raise ValueError("integer value required")
        return int(value)
    if type(value) is not int:
        raise ValueError("integer value required")
    return value


def load_config(path):
    """Return (dataset, cohort, frames, features, cutoffs)."""
    config_path = Path(path).resolve()
    root = config_path.parent
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError("configuration must be a JSON object")
    cohort_spec = config["cohort"]
    if isinstance(cohort_spec, list):
        cohort = cohort_spec
    elif isinstance(cohort_spec, dict):
        cohort_path = _file(root, cohort_spec["path"])
        frame = _records(cohort_path, _kind(cohort_path, cohort_spec))
        cohort = frame[cohort_spec["column"]].tolist()
    else:
        raise ValueError("cohort must be a list or file declaration")
    if not cohort or any(not isinstance(item, str) or not item for item in cohort):
        raise ValueError("cohort requires nonempty string identifiers")
    tables = []
    frames = {}
    for item in config["tables"]:
        columns = tuple(ColumnSpec(**col) for col in item.get("columns", []))
        table = TableSpec(item["name"], columns, item.get("entity_column", "account_id"),
                          item.get("event_id_column", "event_id"),
                          item.get("event_time_column", "event_time"),
                          item.get("available_at_column", "available_at"))
        source = _file(root, item["path"])
        kind = _kind(source, item)
        frame = _records(source, kind)
        expected_cols = (table.event_id_column, table.entity_column,
                         table.event_time_column, table.available_at_column,
                         *(col.name for col in columns))
        if kind == "jsonl" and frame.empty and len(frame.columns) == 0:
            frame = pd.DataFrame(columns=list(expected_cols))
        for column in columns:
            if column.kind == "integer" and column.name in frame:
                frame[column.name] = frame[column.name].map(_integer)
        tables.append(table)
        frames[table.name] = frame
    dataset = DatasetSpec(tuple(tables), config.get("entity_key", "account_id"))
    features = []
    for item in config["features"]:
        feature = Feature(item["name"], item["table"], item["window_s"], item["agg"],
                          item.get("version", 1), measure=item.get("measure"),
                          filters=tuple(FilterSpec(**f) for f in item.get("filters", [])),
                          empty_value=item.get("empty_value", 0))
        features.append(feature)
    cutoffs = config["cutoffs"]
    if not isinstance(cutoffs, list) or not cutoffs:
        raise ValueError("cutoffs must be a nonempty list")
    return dataset, cohort, frames, tuple(features), cutoffs
