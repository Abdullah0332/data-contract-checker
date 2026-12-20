"""Run every check a contract declares against one table."""

from __future__ import annotations

import datetime as dt
from dataclasses import replace

import pandas as pd

from . import checks
from .coercion import Coerced, coerce
from .contract import ColumnSpec, Contract
from .result import FAIL, WARN, CheckResult, ValidationResult


def validate(
    df: pd.DataFrame,
    contract: Contract,
    *,
    now: dt.datetime | None = None,
    previous_row_count: int | None = None,
    max_examples: int = 5,
) -> ValidationResult:
    """Check ``df`` against ``contract``; ``now`` defaults to the current UTC time."""
    now = now or dt.datetime.now(dt.UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.UTC)

    # Example rows are reported by position, so the index must be 0..n-1.
    df = df.reset_index(drop=True)
    actual = [str(c) for c in df.columns]
    expected = [c.name for c in contract.columns]

    result = ValidationResult(contract=contract.name, row_count=len(df), column_count=len(actual))
    result.results.append(checks.check_columns_present(actual, expected))
    if not contract.allow_extra_columns:
        result.results.append(checks.check_no_extra_columns(actual, expected))

    coerced_by_column: dict[str, Coerced] = {}
    for spec in contract.columns:
        if spec.name not in df.columns:
            continue  # already reported by columns_present
        raw = df[spec.name]
        coerced = coerce(raw, spec)
        coerced_by_column[spec.name] = coerced
        for outcome in _column_checks(raw, spec, coerced, max_examples):
            result.results.append(_apply_severity(outcome, spec.severity))

    for key in contract.unique_keys:
        result.results.append(checks.check_unique_key(df, key, max_examples))

    if contract.row_count:
        outcome = checks.check_row_count(len(df), contract.row_count)
        result.results.append(_apply_severity(outcome, contract.row_count.severity))

    if contract.freshness:
        spec = contract.freshness
        outcome = checks.check_freshness(coerced_by_column.get(spec.column), spec, now)
        result.results.append(_apply_severity(outcome, spec.severity))

    if contract.row_count_drift:
        spec = contract.row_count_drift
        outcome = checks.check_row_count_drift(len(df), previous_row_count, spec)
        result.results.append(_apply_severity(outcome, spec.severity))

    return result


def _column_checks(raw: pd.Series, spec: ColumnSpec, coerced: Coerced, max_examples: int) -> list[CheckResult]:
    outcomes = [checks.check_type(raw, spec, coerced, max_examples)]
    if not spec.nullable:
        outcomes.append(checks.check_not_null(raw, spec, max_examples))
    if spec.unique:
        outcomes.append(checks.check_unique(raw, spec, max_examples))

    # The remaining checks need converted values, which a column of the wrong physical type does not have.
    if coerced.dtype_error:
        return outcomes
    if spec.min is not None or spec.max is not None:
        outcomes.append(checks.check_range(raw, spec, coerced, max_examples))
    if spec.allowed_values is not None:
        outcomes.append(checks.check_allowed_values(raw, spec, coerced, max_examples))
    if spec.pattern is not None:
        outcomes.append(checks.check_pattern(raw, spec, coerced, max_examples))
    return outcomes


def _apply_severity(outcome: CheckResult, severity: str) -> CheckResult:
    if outcome.status == FAIL and severity == "warn":
        return replace(outcome, status=WARN)
    return outcome
