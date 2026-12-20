"""Convert a raw column to the type its contract declares and record the rows that do not fit."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from pandas.api import types as ptypes

from .contract import ColumnSpec

_BOOLEAN_TEXT = {"true": True, "false": False, "1": True, "0": False, "yes": True, "no": False}


@dataclass
class Coerced:
    values: pd.Series  # converted values; null where the raw value was null or invalid
    invalid: pd.Series  # True where a non-null raw value does not fit the declared type
    dtype_error: str | None = None  # set when the whole column has the wrong physical type


def coerce(series: pd.Series, spec: ColumnSpec) -> Coerced:
    if _is_text(series):
        return _coerce_text(series, spec)
    return _coerce_typed(series, spec)


def _is_text(series: pd.Series) -> bool:
    # StringDtype is what pandas 3 gives for text; object covers columns of mixed Python objects.
    return ptypes.is_object_dtype(series.dtype) or isinstance(series.dtype, pd.StringDtype)


def _coerce_text(series: pd.Series, spec: ColumnSpec) -> Coerced:
    present = series.notna()

    if spec.type == "string":
        is_str = series.map(lambda v: isinstance(v, str), na_action="ignore")
        invalid = present & ~is_str.where(present, True).astype(bool)
        return Coerced(series, invalid)

    # Object columns from Parquet can hold dates, Decimals or bools; compare their text form.
    text = series.map(lambda v: str(v).strip(), na_action="ignore").astype("object")

    if spec.type == "integer":
        is_int = text.str.fullmatch(r"[+-]?\d+").where(present, False).astype(bool)
        values = pd.to_numeric(text.where(is_int), errors="coerce")
    elif spec.type == "float":
        values = pd.to_numeric(text, errors="coerce").astype("float64")
        values = values.where(np.isfinite(values))  # "inf" and "nan" are not valid measurements
    elif spec.type == "boolean":
        values = text.str.lower().map(_BOOLEAN_TEXT)
    elif spec.type == "date":
        values = pd.to_datetime(text, format=spec.format or "%Y-%m-%d", errors="coerce", utc=True)
    else:  # datetime
        values = pd.to_datetime(text, format=spec.format or "ISO8601", errors="coerce", utc=True)

    return Coerced(values, present & values.isna())


def _coerce_typed(series: pd.Series, spec: ColumnSpec) -> Coerced:
    dtype = series.dtype
    present = series.notna()
    nothing_invalid = pd.Series(False, index=series.index)

    def mismatch() -> Coerced:
        return Coerced(series, nothing_invalid, f"physical type is {dtype}, contract declares {spec.type}")

    is_bool = ptypes.is_bool_dtype(dtype)
    is_number = ptypes.is_numeric_dtype(dtype) and not is_bool

    if spec.type == "integer":
        if ptypes.is_integer_dtype(dtype):
            return Coerced(series.astype("float64"), nothing_invalid)
        if ptypes.is_float_dtype(dtype):
            # pandas reads an integer Parquet column that contains nulls as float64.
            values = series.astype("float64")
            fractional = present & (values % 1 != 0)
            return Coerced(values.where(~fractional), fractional)
        return mismatch()

    if spec.type == "float":
        if not is_number:
            return mismatch()
        values = series.astype("float64")
        infinite = present & ~np.isfinite(values)
        return Coerced(values.where(~infinite), infinite)

    if spec.type == "boolean":
        return Coerced(series, nothing_invalid) if is_bool else mismatch()

    if spec.type in ("date", "datetime"):
        if not ptypes.is_datetime64_any_dtype(dtype):
            return mismatch()
        values = series.dt.tz_localize("UTC") if series.dt.tz is None else series.dt.tz_convert("UTC")
        return Coerced(values, nothing_invalid)

    return mismatch()  # declared string, stored as a number, boolean or timestamp
