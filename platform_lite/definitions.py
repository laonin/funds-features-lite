"""Feature declarations. Amounts are invented integer test units."""
from dataclasses import dataclass
import re

TABLES = ("deposits", "withdrawals")
AGGS = {"count": "COUNT(e.event_id)", "sum": "SUM(e.units)", "max": "MAX(e.units)"}


@dataclass(frozen=True)
class Feature:
    name: str
    table: str
    window_s: int
    agg: str
    version: int = 1

    def __post_init__(self):
        if not re.fullmatch(r"[a-z][a-z0-9_]*", self.name):
            raise ValueError("invalid feature name")
        if self.table not in TABLES or self.agg not in AGGS:
            raise ValueError("unknown source or aggregation")
        if type(self.window_s) is not int or not 0 < self.window_s <= 366 * 86400:
            raise ValueError("window must be 1 second to 366 days")
        if type(self.version) is not int or self.version <= 0:
            raise ValueError("version must be a positive integer")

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
