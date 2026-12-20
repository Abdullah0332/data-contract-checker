"""Read a CSV or Parquet file into a DataFrame without guessing types."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

_CSV_SUFFIXES = (".csv", ".csv.gz")
_PARQUET_SUFFIXES = (".parquet", ".pq")


class DataFileError(ValueError):
    """The data file is missing, unreadable or in an unsupported format."""


def read_table(path: str | Path, null_values: tuple[str, ...] = ("",)) -> pd.DataFrame:
    """Load a CSV as text, where only ``null_values`` count as null, or a Parquet file with its own types."""
    path = Path(path)
    name = path.name.lower()
    if not path.is_file():
        raise DataFileError(f"data file not found: {path}")

    try:
        if name.endswith(_CSV_SUFFIXES):
            return pd.read_csv(path, dtype=str, keep_default_na=False, na_values=list(null_values))
        if name.endswith(_PARQUET_SUFFIXES):
            return pd.read_parquet(path)
    except (ValueError, OSError, pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        raise DataFileError(f"cannot read {path}: {exc}") from exc

    supported = ", ".join(_CSV_SUFFIXES + _PARQUET_SUFFIXES)
    raise DataFileError(f"unsupported file type: {path.name} (supported: {supported})")
