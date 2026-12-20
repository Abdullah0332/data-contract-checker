"""The individual checks. Each one returns a CheckResult with status pass, fail or skip."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Any

import pandas as pd

from .coercion import Coerced
from .contract import ColumnSpec, DriftSpec, FreshnessSpec, RowCountSpec
from .result import FAIL, PASS, SKIP, CheckResult, Example


def check_type(raw: pd.Series, spec: ColumnSpec, coerced: Coerced, max_examples: int) -> CheckResult:
    if coerced.dtype_error:
        return CheckResult("type", spec.name, FAIL, coerced.dtype_error, failed_rows=len(raw))
    return _rows_result(
        "type",
        spec.name,
        raw,
        coerced.invalid,
        max_examples,
        ok=f"all values are valid {spec.type}",
        bad=lambda n: f"{n} value(s) are not valid {spec.type}",
    )


def check_not_null(raw: pd.Series, spec: ColumnSpec, max_examples: int) -> CheckResult:
    return _rows_result(
        "not_null",
        spec.name,
        raw,
        raw.isna(),
        max_examples,
        ok="no nulls",
        bad=lambda n: f"{n} null value(s) ({n / len(raw):.1%} of {len(raw)} rows)",
    )


def check_unique(raw: pd.Series, spec: ColumnSpec, max_examples: int) -> CheckResult:
    # Nulls are not compared with each other, as in a SQL UNIQUE constraint.
    duplicated = raw.notna() & raw.duplicated(keep=False)
    distinct = raw[duplicated].nunique()
    return _rows_result(
        "unique",
        spec.name,
        raw,
        duplicated,
        max_examples,
        ok="no duplicates",
        bad=lambda n: f"{n} row(s) share {distinct} duplicated value(s)",
    )


def check_range(raw: pd.Series, spec: ColumnSpec, coerced: Coerced, max_examples: int) -> CheckResult:
    values = coerced.values
    outside = pd.Series(False, index=raw.index)
    if spec.min is not None:
        outside |= values < spec.min
    if spec.max is not None:
        outside |= values > spec.max
    bounds = _describe_bounds(spec.min, spec.max)
    return _rows_result(
        "range",
        spec.name,
        raw,
        outside,
        max_examples,
        ok=f"all values are {bounds}",
        bad=lambda n: f"{n} value(s) are not {bounds}",
    )


def check_allowed_values(raw: pd.Series, spec: ColumnSpec, coerced: Coerced, max_examples: int) -> CheckResult:
    # Rows that already failed the type check are not reported a second time here.
    comparable = raw.notna() & ~coerced.invalid
    not_allowed = comparable & ~coerced.values.isin(spec.allowed_values)
    distinct = raw[not_allowed].nunique()
    return _rows_result(
        "allowed_values",
        spec.name,
        raw,
        not_allowed,
        max_examples,
        ok=f"all values are in the allowed set of {len(spec.allowed_values)}",
        bad=lambda n: f"{n} row(s) hold {distinct} value(s) outside the allowed set",
    )


def check_pattern(raw: pd.Series, spec: ColumnSpec, coerced: Coerced, max_examples: int) -> CheckResult:
    comparable = raw.notna() & ~coerced.invalid
    matches = raw.where(comparable).str.fullmatch(spec.pattern)
    no_match = comparable & ~matches.where(comparable, True).astype(bool)
    return _rows_result(
        "pattern",
        spec.name,
        raw,
        no_match,
        max_examples,
        ok=f"all values match {spec.pattern}",
        bad=lambda n: f"{n} value(s) do not match {spec.pattern}",
    )


def check_unique_key(df: pd.DataFrame, key: tuple[str, ...], max_examples: int) -> CheckResult:
    label = ", ".join(key)
    missing = [c for c in key if c not in df.columns]
    if missing:
        return CheckResult("unique_key", label, SKIP, f"column(s) missing: {', '.join(missing)}")

    subset = df[list(key)]
    complete = subset.notna().all(axis=1)
    duplicated = complete & subset.duplicated(keep=False)
    shown = subset.astype("object").apply(lambda row: " | ".join(str(v) for v in row), axis=1)
    return _rows_result(
        "unique_key",
        label,
        shown,
        duplicated,
        max_examples,
        ok="no duplicate keys",
        bad=lambda n: f"{n} row(s) have a key that appears more than once",
    )


def check_columns_present(actual: list[str], expected: list[str]) -> CheckResult:
    missing = [c for c in expected if c not in actual]
    if missing:
        return CheckResult("columns_present", None, FAIL, f"missing column(s): {', '.join(missing)}")
    return CheckResult("columns_present", None, PASS, f"all {len(expected)} declared columns are present")


def check_no_extra_columns(actual: list[str], expected: list[str]) -> CheckResult:
    extra = [c for c in actual if c not in expected]
    if extra:
        return CheckResult("no_extra_columns", None, FAIL, f"undeclared column(s): {', '.join(extra)}")
    return CheckResult("no_extra_columns", None, PASS, "no undeclared columns")


def check_row_count(row_count: int, spec: RowCountSpec) -> CheckResult:
    bounds = _describe_bounds(spec.min, spec.max)
    too_few = spec.min is not None and row_count < spec.min
    too_many = spec.max is not None and row_count > spec.max
    if too_few or too_many:
        return CheckResult("row_count", None, FAIL, f"{row_count} rows, expected {bounds}")
    return CheckResult("row_count", None, PASS, f"{row_count} rows, {bounds}")


def check_freshness(coerced: Coerced | None, spec: FreshnessSpec, now: dt.datetime) -> CheckResult:
    if coerced is None:
        return CheckResult("freshness", spec.column, SKIP, "column is missing")
    if coerced.dtype_error:
        return CheckResult("freshness", spec.column, SKIP, "column does not hold timestamps")

    newest = coerced.values.max()
    if pd.isna(newest):
        return CheckResult("freshness", spec.column, FAIL, "no valid timestamps to measure freshness from")

    age_hours = (pd.Timestamp(now) - newest).total_seconds() / 3600
    detail = f"newest value {newest.isoformat()} is {age_hours:.1f}h old, limit {spec.max_age_hours:g}h"
    return CheckResult("freshness", spec.column, FAIL if age_hours > spec.max_age_hours else PASS, detail)


def check_row_count_drift(row_count: int, previous: int | None, spec: DriftSpec) -> CheckResult:
    if previous is None:
        return CheckResult("row_count_drift", None, SKIP, "no previous run to compare with")
    if previous == 0:
        # A percentage change from zero is undefined, so only "still empty" passes.
        status = PASS if row_count == 0 else FAIL
        return CheckResult("row_count_drift", None, status, f"{row_count} rows, previous run had 0")

    change_pct = (row_count - previous) / previous * 100
    detail = f"{row_count} rows vs {previous} in the previous run ({change_pct:+.1f}%, limit ±{spec.max_change_pct:g}%)"
    return CheckResult("row_count_drift", None, FAIL if abs(change_pct) > spec.max_change_pct else PASS, detail)


def _rows_result(
    check: str,
    column: str,
    raw: pd.Series,
    failing: pd.Series,
    max_examples: int,
    *,
    ok: str,
    bad: Callable[[int], str],
) -> CheckResult:
    """Turn a boolean mask of failing rows into a result with a few example rows."""
    count = int(failing.sum())
    if count == 0:
        return CheckResult(check, column, PASS, ok)

    sample = raw[failing].head(max_examples)
    examples = tuple(Example(row=int(position) + 1, value=_plain(value)) for position, value in sample.items())
    return CheckResult(check, column, FAIL, bad(count), failed_rows=count, examples=examples)


def _plain(value: Any) -> Any:
    """Make a cell value safe to print and to serialise as JSON."""
    if value is None or (not isinstance(value, (list, tuple, dict)) and pd.isna(value)):
        return None
    if hasattr(value, "item"):  # numpy scalar
        value = value.item()
    if isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def _describe_bounds(lower: Any, upper: Any) -> str:
    def show(bound: Any) -> str:
        return bound.isoformat() if isinstance(bound, pd.Timestamp) else f"{bound:g}"

    if lower is not None and upper is not None:
        return f"between {show(lower)} and {show(upper)}"
    if lower is not None:
        return f">= {show(lower)}"
    return f"<= {show(upper)}"
