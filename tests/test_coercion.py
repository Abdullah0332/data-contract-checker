from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from contract_checker.coercion import coerce
from contract_checker.contract import ColumnSpec


def text(values: list) -> pd.Series:
    """A column as read_table returns it for CSV: strings, with None for empty cells."""
    return pd.Series(values, dtype="object")


def invalid_values(series: pd.Series, col_type: str, **spec) -> list:
    result = coerce(series, ColumnSpec(name="c", type=col_type, **spec))
    assert result.dtype_error is None
    return series[result.invalid].tolist()


@pytest.mark.parametrize(
    ("col_type", "values", "expected_invalid"),
    [
        ("integer", ["1", "-7", "+3", " 42 ", "1.0", "1e3", "abc", None], ["1.0", "1e3", "abc"]),
        ("float", ["1", "2.5", "-1e3", "nan", "inf", "N/A", None], ["nan", "inf", "N/A"]),
        ("boolean", ["true", "FALSE", "1", "0", "Yes", "no", "maybe", "2", None], ["maybe", "2"]),
        (
            "date",
            ["2026-12-01", "2026-02-30", "01/12/2026", "2026-12-01T10:00:00", None],
            ["2026-02-30", "01/12/2026", "2026-12-01T10:00:00"],
        ),
        (
            "datetime",
            ["2026-12-01T10:00:00Z", "2026-12-01 10:00:00", "2026-12-01T10:00:00+01:00", "yesterday", None],
            ["yesterday"],
        ),
        ("string", ["a", "", "123", None], []),
    ],
)
def test_text_columns(col_type, values, expected_invalid):
    assert invalid_values(text(values), col_type) == expected_invalid


def test_text_values_are_converted():
    result = coerce(text(["10", "x", None]), ColumnSpec(name="c", type="integer"))
    assert result.values.iloc[0] == 10
    assert result.values.iloc[1:].isna().all()


def test_datetime_text_is_converted_to_utc():
    result = coerce(text(["2026-12-01T10:00:00+01:00", "2026-12-01T10:00:00"]), ColumnSpec(name="c", type="datetime"))
    assert result.values.tolist() == [pd.Timestamp("2026-12-01T09:00:00Z"), pd.Timestamp("2026-12-01T10:00:00Z")]


def test_custom_date_format():
    assert invalid_values(text(["01/12/2026", "2026-12-01"]), "date", format="%d/%m/%Y") == ["2026-12-01"]


def test_pandas_string_dtype_takes_the_text_path():
    series = pd.Series(["1", "x", None], dtype="string")
    assert invalid_values(series, "integer") == ["x"]


def test_object_column_with_python_values():
    # Parquet date32 columns arrive as Python date objects, nullable booleans as True/False/None.
    assert invalid_values(pd.Series([dt.date(2026, 12, 1), None], dtype="object"), "date") == []
    assert invalid_values(pd.Series([True, False, None], dtype="object"), "boolean") == []
    assert invalid_values(pd.Series(["a", 5, None], dtype="object"), "string") == [5]


@pytest.mark.parametrize(
    ("series", "col_type"),
    [
        (pd.Series([1, 2, 3]), "integer"),
        (pd.Series([1, None, 3], dtype="Int64"), "integer"),
        (pd.Series([1.0, np.nan, 3.0]), "integer"),  # integer column with nulls, as pandas reads it
        (pd.Series([1, 2]), "float"),
        (pd.Series([1.5, np.nan]), "float"),
        (pd.Series([True, False]), "boolean"),
        (pd.Series(pd.to_datetime(["2026-12-01", None])), "datetime"),
        (pd.Series(pd.to_datetime(["2026-12-01"], utc=True)), "date"),
    ],
)
def test_typed_columns_that_match(series, col_type):
    assert invalid_values(series, col_type) == []


@pytest.mark.parametrize(
    ("series", "col_type"),
    [
        (pd.Series([True, False]), "integer"),
        (pd.Series([True, False]), "float"),
        (pd.Series([1, 0]), "boolean"),
        (pd.Series([1, 2]), "string"),
        (pd.Series([1, 2]), "datetime"),
        (pd.Series(pd.to_datetime(["2026-12-01"])), "float"),
    ],
)
def test_typed_columns_with_wrong_physical_type(series, col_type):
    result = coerce(series, ColumnSpec(name="c", type=col_type))
    assert result.dtype_error is not None
    assert col_type in result.dtype_error


def test_typed_float_rows_that_do_not_fit():
    assert invalid_values(pd.Series([1.0, 2.5, np.nan]), "integer") == [2.5]
    assert invalid_values(pd.Series([1.0, np.inf]), "float") == [np.inf]


def test_naive_typed_timestamps_are_read_as_utc():
    result = coerce(pd.Series(pd.to_datetime(["2026-12-01T10:00:00"])), ColumnSpec(name="c", type="datetime"))
    assert result.values.iloc[0] == pd.Timestamp("2026-12-01T10:00:00Z")
