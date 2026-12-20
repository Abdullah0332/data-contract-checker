"""Generate the SYNTHETIC order files in examples/data/ from a fixed seed."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

OUT_DIR = Path(__file__).resolve().parents[1] / "examples" / "data"
SEED = 20261201

STATUSES = ["placed", "paid", "shipped", "cancelled", "refunded"]
COUNTRIES = ["DE", "AT", "CH", "NL", "FR", "PL"]


def make_orders(rng: np.random.Generator, rows: int, first_id: int, start: str, end: str) -> pd.DataFrame:
    """Clean orders with timestamps spread evenly at random between start and end (UTC)."""
    start_s = pd.Timestamp(start, tz="UTC").timestamp()
    end_s = pd.Timestamp(end, tz="UTC").timestamp()
    created = np.sort(rng.uniform(start_s, end_s, size=rows)).astype("int64")

    return pd.DataFrame(
        {
            "order_id": np.arange(first_id, first_id + rows),
            "customer_id": rng.integers(1000, 1400, size=rows),
            "amount_eur": np.round(rng.gamma(shape=2.0, scale=40.0, size=rows) + 1, 2),
            "status": rng.choice(STATUSES, size=rows, p=[0.15, 0.35, 0.40, 0.06, 0.04]),
            "country": rng.choice(COUNTRIES, size=rows),
            "created_at": pd.to_datetime(created, unit="s", utc=True),
            "is_gift": rng.random(rows) < 0.1,
            "coupon_code": np.where(rng.random(rows) < 0.2, "WELCOME10", None),
        }
    )


def to_csv_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Render every column as the text a CSV export would contain."""
    out = df.astype("object")
    out["created_at"] = df["created_at"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    out["is_gift"] = df["is_gift"].map({True: "true", False: "false"})
    return out


def inject_defects(csv_frame: pd.DataFrame, rng: np.random.Generator) -> tuple[pd.DataFrame, dict[str, int]]:
    """Break a known number of cells. Every defect lands on a different row."""
    bad = csv_frame.copy()
    plan = {
        "duplicate_order_id": 4,
        "null_customer_id": 3,
        "negative_amount": 5,
        "non_numeric_amount": 2,
        "unknown_status": 6,
        "lowercase_country": 3,
        "malformed_created_at": 2,
    }
    rows = iter(rng.choice(len(bad), size=sum(plan.values()) + plan["duplicate_order_id"], replace=False))

    def take(count: int) -> list[int]:
        return [int(next(rows)) for _ in range(count)]

    # Each duplicate copies the order_id of another untouched row, so 4 defects involve 8 rows.
    for target, source in zip(take(4), take(4), strict=True):
        bad.loc[target, "order_id"] = bad.loc[source, "order_id"]
    bad.loc[take(3), "customer_id"] = None
    for row in take(5):
        bad.loc[row, "amount_eur"] = -abs(float(bad.loc[row, "amount_eur"]))
    bad.loc[take(2), "amount_eur"] = "N/A"
    bad.loc[take(6), "status"] = "PAID"
    for row in take(3):
        bad.loc[row, "country"] = str(bad.loc[row, "country"]).lower()
    bad.loc[take(2), "created_at"] = "01/12/2026 10:00"

    bad["internal_note"] = ""
    plan["undeclared_column"] = 1
    return bad, plan


def main() -> None:
    rng = np.random.default_rng(SEED)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    day1 = make_orders(rng, rows=500, first_id=100_000, start="2026-11-30T00:00:00", end="2026-12-01T23:59:59")
    to_csv_frame(day1).to_csv(OUT_DIR / "orders_day1.csv", index=False)
    day1.to_parquet(OUT_DIR / "orders_day1.parquet", index=False)

    # Day 2 is a short, stale export: fewer rows, and nothing newer than midday on 1 December.
    day2 = make_orders(rng, rows=320, first_id=100_500, start="2026-11-30T00:00:00", end="2026-12-01T12:00:00")
    day2_bad, plan = inject_defects(to_csv_frame(day2), rng)
    day2_bad.to_csv(OUT_DIR / "orders_day2.csv", index=False)

    (OUT_DIR / "injected_defects.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(day1)} clean rows and {len(day2_bad)} rows with defects to {OUT_DIR}")


if __name__ == "__main__":
    main()
