"""Offline, seeded, entirely fictitious fixtures. No account discovery from events."""
from datetime import datetime, timedelta, timezone
import random
import pandas as pd

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
COLUMNS = ["event_id", "account_id", "event_time", "available_at", "units"]


def generate(seed=73, size=100):
    rng = random.Random(seed)
    accounts = [f"SIM-{i:04d}" for i in range(size)]
    rows = {"deposits": [], "withdrawals": []}
    instants = [START + timedelta(hours=h) for h in range(24, 73, 2)]

    def add(table, account, moment, units, delay):
        events = rows[table]
        events.append((f"SIM-{table}-{len(events):06d}", account, moment,
                       moment + timedelta(seconds=delay), units))

    for account in accounts:
        for day in range(3):
            for source in rows:
                for _ in range(rng.randint(1, 6)):
                    ts = START + timedelta(days=day, seconds=rng.randrange(86400))
                    delay = rng.choice([0, 2, 15, 60, 90, 14400])
                    add(source, account, ts, rng.randint(1, 90), delay)
    # Deliberate shift in the last 50 minutes, independent of any real activity.
    for account in accounts[:size // 3]:
        for _ in range(8):
            ts = instants[-1] - timedelta(seconds=rng.randint(30, 3000))
            add("withdrawals", account, ts, rng.randint(140, 300), 5)
    return accounts, {k: pd.DataFrame(v, columns=COLUMNS) for k, v in rows.items()}, instants
