"""Time the checker on a larger SYNTHETIC order file."""

from __future__ import annotations

import argparse
import datetime as dt
import time
from pathlib import Path

import numpy as np
from make_sample_data import make_orders, to_csv_frame

from contract_checker import load_contract, read_table, validate

ROOT = Path(__file__).resolve().parents[1]
NOW = dt.datetime(2026, 12, 2, 6, 0, tzinfo=dt.UTC)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", type=int, default=1_000_000)
    args = parser.parse_args()

    out_dir = ROOT / "data" / "bench"
    out_dir.mkdir(parents=True, exist_ok=True)
    orders = make_orders(
        np.random.default_rng(1), args.rows, first_id=1, start="2026-11-30T00:00:00", end="2026-12-01T23:59:59"
    )
    csv_path = out_dir / f"orders_{args.rows}.csv"
    parquet_path = out_dir / f"orders_{args.rows}.parquet"
    to_csv_frame(orders).to_csv(csv_path, index=False)
    orders.to_parquet(parquet_path, index=False)

    contract = load_contract(ROOT / "examples" / "contracts" / "orders.yml")
    for path in (csv_path, parquet_path):
        started = time.perf_counter()
        df = read_table(path, contract.null_values)
        loaded = time.perf_counter()
        result = validate(df, contract, now=NOW)
        finished = time.perf_counter()
        size_mb = path.stat().st_size / 1e6
        print(
            f"{path.name}: {size_mb:.1f} MB, {result.row_count} rows, "
            f"read {loaded - started:.2f}s, validate {finished - loaded:.2f}s, "
            f"{len(result.results)} checks, passed={result.passed()}"
        )


if __name__ == "__main__":
    main()
