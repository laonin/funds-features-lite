"""Validated declarations for event datasets and point-in-time features."""
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
import re

MIN_I64 = -(1 << 63)
MAX_I64 = (1 << 63) - 1
IDENTIFIER = re.compile(r"[a-z][a-z0-9_]*\Z")
CORE = {"event_id", "account_id", "event_us", "known_us"}
TABLES = ("deposits", "withdrawals")
AGGS = ("count", "sum", "min", "max", "count_distinct")


def valid_name(value):
    if not isinstance(value, str) or IDENTIFIER.fullmatch(value) is None:
        raise ValueError(f"invalid identifier: {value!r}")
    return value


def int64(value):
    if value < MIN_I64 or value > MAX_I64:
        raise OverflowError("signed 64-bit integer overflow")
    return value


@dataclass(frozen=True)
class ColumnSpec:
    name: str
    kind: str = "integer"
    scale: int = 0
    min_value: object = None
    max_value: object = None

    def __post_init__(self):
        valid_name(self.name)
        if self.name in CORE:
            raise ValueError("reserved column name")
        if self.kind not in ("integer", "decimal", "text"):
            raise ValueError("unknown column kind")
        if type(self.scale) is not int or not 0 <= self.scale <= 9:
            raise ValueError("decimal scale must be 0 to 9")
        if self.kind != "decimal" and self.scale:
            raise ValueError("scale requires decimal kind")
        if self.kind == "text" and (self.min_value is not None or self.max_value is not None):
            raise ValueError("text range is unsupported")
        if self.kind != "text":
            for bound in (self.min_value, self.max_value):
                if bound is not None:
                    self._scaled(bound, check_range=False)
            if (self.min_value is not None and self.max_value is not None
                    and self._scaled(self.min_value, False) > self._scaled(self.max_value, False)):
                raise ValueError("inverted column range")

    def _scaled(self, value, check_range=True):
        if self.kind == "integer":
            if type(value) is not int:
                raise ValueError("integer value required")
            number = int64(value)
        else:
            if isinstance(value, bool) or isinstance(value, float) or not isinstance(value, (str, int, Decimal)):
                raise ValueError("decimal requires string, Decimal, or integer")
            try:
                decimal = Decimal(value)
                scaled = decimal * (10 ** self.scale)
            except (InvalidOperation, ValueError, OverflowError) as error:
                raise ValueError("invalid decimal") from error
            if (not decimal.is_finite()
                    or -decimal.as_tuple().exponent > self.scale
                    or scaled != scaled.to_integral_value()):
                raise ValueError("excess fractional digits")
            number = int64(int(scaled))
        if check_range:
            if self.min_value is not None and number < self._scaled(self.min_value, False):
                raise ValueError("value below declared minimum")
            if self.max_value is not None and number > self._scaled(self.max_value, False):
                raise ValueError("value above declared maximum")
        return number

    def parse(self, value):
        if self.kind == "text":
            if not isinstance(value, str) or not value:
                raise ValueError("nonempty text required")
            return value
        return self._scaled(value)


@dataclass(frozen=True)
class TableSpec:
    name: str
    columns: tuple = ()
    entity_column: str = "account_id"
    event_id_column: str = "event_id"
    event_time_column: str = "event_time"
    available_at_column: str = "available_at"

    def __post_init__(self):
        valid_name(self.name)
        if self.name in {"accounts", "definitions", "dataset_meta", "ticks", "snapshots"}:
            raise ValueError("reserved table name")
        columns = tuple(self.columns)
        object.__setattr__(self, "columns", columns)
        if any(not isinstance(col, ColumnSpec) for col in columns):
            raise ValueError("columns must be ColumnSpec instances")
        if len({col.name for col in columns}) != len(columns):
            raise ValueError("duplicate column name")
        sources = (self.entity_column, self.event_id_column,
                   self.event_time_column, self.available_at_column)
        if any(not isinstance(source, str) or not source for source in sources):
            raise ValueError("invalid source column mapping")
        if len(set(sources)) != 4 or set(sources) & {col.name for col in columns}:
            raise ValueError("overlapping source columns")

    def column(self, name):
        return next((col for col in self.columns if col.name == name), None)


@dataclass(frozen=True)
class DatasetSpec:
    tables: tuple
    entity_key: str = "account_id"

    def __post_init__(self):
        tables = tuple(self.tables)
        object.__setattr__(self, "tables", tables)
        valid_name(self.entity_key)
        if not tables or any(not isinstance(table, TableSpec) for table in tables):
            raise ValueError("dataset needs event tables")
        if len({table.name for table in tables}) != len(tables):
            raise ValueError("duplicate table name")

    def table(self, name):
        return next((table for table in self.tables if table.name == name), None)


FUNDS_DATASET = DatasetSpec(tuple(TableSpec(name, (ColumnSpec(
    "units", min_value=1, max_value=10**12),)) for name in TABLES))


@dataclass(frozen=True)
class FilterSpec:
    column: str
    op: str
    value: object

    def __post_init__(self):
        valid_name(self.column)
        if self.op not in ("eq", "ne", "in"):
            raise ValueError("unknown filter operator")
        if self.op == "in":
            if not isinstance(self.value, (tuple, list)) or not self.value:
                raise ValueError("in filter requires nonempty values")
            object.__setattr__(self, "value", tuple(self.value))


@dataclass(frozen=True)
class Feature:
    name: str
    table: str
    window_s: int
    agg: str
    version: int = 1
    measure: str | None = field(default=None, kw_only=True)
    filters: tuple = field(default=(), kw_only=True)
    empty_value: int | None = field(default=0, kw_only=True)

    def __post_init__(self):
        valid_name(self.name)
        valid_name(self.table)
        if self.agg not in AGGS:
            raise ValueError("unknown aggregation")
        if type(self.window_s) is not int or not 0 < self.window_s <= 366 * 86400:
            raise ValueError("window must be 1 second to 366 days")
        if type(self.version) is not int or self.version <= 0:
            raise ValueError("version must be a positive integer")
        if self.measure is not None:
            valid_name(self.measure)
        filters = tuple(self.filters)
        if any(not isinstance(item, FilterSpec) for item in filters):
            raise ValueError("filters must be FilterSpec instances")
        object.__setattr__(self, "filters", filters)
        if self.empty_value not in (0, None) or type(self.empty_value) not in (int, type(None)):
            raise ValueError("empty_value must be 0 or None")
        if self.empty_value is None and self.agg not in ("min", "max"):
            raise ValueError("only min/max may have nullable empty values")

    @property
    def key(self):
        return f"{self.name}@v{self.version}"


FEATURES = (
    Feature("deposit_count_24h", "deposits", 86400, "count"),
    Feature("deposit_units_24h", "deposits", 86400, "sum"),
    Feature("withdraw_count_1h", "withdrawals", 3600, "count"),
    Feature("withdraw_count_24h", "withdrawals", 86400, "count"),
    Feature("withdraw_units_24h", "withdrawals", 86400, "sum"),
    Feature("withdraw_max_24h", "withdrawals", 86400, "max"),
)
