"""Parse a YAML data contract into typed objects; unknown keys and wrong value types raise ContractError."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

COLUMN_TYPES = ("string", "integer", "float", "boolean", "date", "datetime")
SEVERITIES = ("error", "warn")

_NUMERIC_TYPES = ("integer", "float")
_TEMPORAL_TYPES = ("date", "datetime")


class ContractError(ValueError):
    """The contract file is missing, unreadable or does not follow the schema."""


@dataclass(frozen=True)
class ColumnSpec:
    name: str
    type: str
    nullable: bool = True
    unique: bool = False
    min: Any = None  # float for numeric columns, UTC pd.Timestamp for temporal ones
    max: Any = None
    allowed_values: tuple | None = None
    pattern: str | None = None
    format: str | None = None  # strptime format for date/datetime text
    severity: str = "error"


@dataclass(frozen=True)
class RowCountSpec:
    min: int | None = None
    max: int | None = None
    severity: str = "error"


@dataclass(frozen=True)
class FreshnessSpec:
    column: str
    max_age_hours: float
    severity: str = "error"


@dataclass(frozen=True)
class DriftSpec:
    max_change_pct: float
    severity: str = "error"


@dataclass(frozen=True)
class Contract:
    name: str
    columns: tuple[ColumnSpec, ...]
    description: str = ""
    null_values: tuple[str, ...] = ("",)
    allow_extra_columns: bool = True
    unique_keys: tuple[tuple[str, ...], ...] = ()
    row_count: RowCountSpec | None = None
    freshness: FreshnessSpec | None = None
    row_count_drift: DriftSpec | None = None

    def column(self, name: str) -> ColumnSpec:
        for spec in self.columns:
            if spec.name == name:
                return spec
        raise KeyError(name)


def load_contract(path: str | Path) -> Contract:
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ContractError(f"cannot read contract {path}: {exc.strerror}") from exc
    except yaml.YAMLError as exc:
        raise ContractError(f"contract {path} is not valid YAML: {exc}") from exc
    return parse_contract(raw)


def parse_contract(raw: Any) -> Contract:
    """Build a Contract from the already-loaded YAML document."""
    doc = _mapping(raw, "contract")
    _check_keys(
        doc,
        required={"name", "columns"},
        optional={
            "description",
            "null_values",
            "allow_extra_columns",
            "unique_keys",
            "row_count",
            "freshness",
            "row_count_drift",
        },
        where="contract",
    )

    name = _typed(doc["name"], str, "name")
    if not isinstance(doc["columns"], list) or not doc["columns"]:
        raise ContractError("columns: expected a non-empty list")
    columns = tuple(_parse_column(item, i) for i, item in enumerate(doc["columns"]))

    names = [c.name for c in columns]
    duplicates = sorted({n for n in names if names.count(n) > 1})
    if duplicates:
        raise ContractError(f"columns: declared more than once: {', '.join(duplicates)}")

    contract = Contract(
        name=name,
        columns=columns,
        description=_typed(doc.get("description", ""), str, "description"),
        null_values=_parse_null_values(doc.get("null_values", [""])),
        allow_extra_columns=_typed(doc.get("allow_extra_columns", True), bool, "allow_extra_columns"),
        unique_keys=_parse_unique_keys(doc.get("unique_keys", []), names),
        row_count=_parse_row_count(doc.get("row_count")),
        freshness=_parse_freshness(doc.get("freshness"), columns),
        row_count_drift=_parse_drift(doc.get("row_count_drift")),
    )
    return contract


def _parse_column(raw: Any, index: int) -> ColumnSpec:
    where = f"columns[{index}]"
    item = _mapping(raw, where)
    _check_keys(
        item,
        required={"name", "type"},
        optional={"nullable", "unique", "min", "max", "allowed_values", "pattern", "format", "severity"},
        where=where,
    )
    name = _typed(item["name"], str, f"{where}.name")
    where = f"column '{name}'"

    col_type = item["type"]
    if col_type not in COLUMN_TYPES:
        raise ContractError(f"{where}: type must be one of {', '.join(COLUMN_TYPES)}, got {col_type!r}")

    lower = _parse_bound(item.get("min"), col_type, f"{where}.min")
    upper = _parse_bound(item.get("max"), col_type, f"{where}.max")
    if lower is not None and upper is not None and lower > upper:
        raise ContractError(f"{where}: min is greater than max")

    allowed = item.get("allowed_values")
    if allowed is not None:
        if col_type not in ("string", "integer"):
            raise ContractError(f"{where}: allowed_values is only supported for string and integer columns")
        if not isinstance(allowed, list) or not allowed:
            raise ContractError(f"{where}.allowed_values: expected a non-empty list")
        expected = str if col_type == "string" else int
        for value in allowed:
            if isinstance(value, bool) or not isinstance(value, expected):
                raise ContractError(f"{where}.allowed_values: {value!r} is not a valid {col_type}")
        allowed = tuple(allowed)

    pattern = item.get("pattern")
    if pattern is not None:
        if col_type != "string":
            raise ContractError(f"{where}: pattern is only supported for string columns")
        try:
            re.compile(_typed(pattern, str, f"{where}.pattern"))
        except re.error as exc:
            raise ContractError(f"{where}.pattern: invalid regular expression: {exc}") from exc

    fmt = item.get("format")
    if fmt is not None:
        if col_type not in _TEMPORAL_TYPES:
            raise ContractError(f"{where}: format is only supported for date and datetime columns")
        _typed(fmt, str, f"{where}.format")

    return ColumnSpec(
        name=name,
        type=col_type,
        nullable=_typed(item.get("nullable", True), bool, f"{where}.nullable"),
        unique=_typed(item.get("unique", False), bool, f"{where}.unique"),
        min=lower,
        max=upper,
        allowed_values=allowed,
        pattern=pattern,
        format=fmt,
        severity=_parse_severity(item.get("severity", "error"), where),
    )


def _parse_bound(value: Any, col_type: str, where: str) -> Any:
    if value is None:
        return None
    if col_type in _NUMERIC_TYPES:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ContractError(f"{where}: expected a number, got {value!r}")
        return float(value)
    if col_type in _TEMPORAL_TYPES:
        # YAML already turns 2026-01-31 into a date object; quoted strings are also accepted.
        if not isinstance(value, (str, dt.date)):
            raise ContractError(f"{where}: expected an ISO date or datetime, got {value!r}")
        try:
            stamp = pd.Timestamp(value)
        except (ValueError, TypeError) as exc:
            raise ContractError(f"{where}: cannot parse {value!r} as a date or datetime") from exc
        return to_utc(stamp)
    raise ContractError(f"{where}: min/max are only supported for numeric, date and datetime columns")


def _parse_null_values(raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, list) or not all(isinstance(v, str) for v in raw):
        raise ContractError("null_values: expected a list of strings")
    return tuple(raw)


def _parse_unique_keys(raw: Any, column_names: list[str]) -> tuple[tuple[str, ...], ...]:
    if not isinstance(raw, list):
        raise ContractError("unique_keys: expected a list of column lists")
    keys = []
    for i, key in enumerate(raw):
        if not isinstance(key, list) or len(key) < 2 or not all(isinstance(c, str) for c in key):
            raise ContractError(
                f"unique_keys[{i}]: expected a list of two or more column names "
                "(use 'unique: true' on the column for a single-column key)"
            )
        unknown = [c for c in key if c not in column_names]
        if unknown:
            raise ContractError(f"unique_keys[{i}]: unknown column(s): {', '.join(unknown)}")
        keys.append(tuple(key))
    return tuple(keys)


def _parse_row_count(raw: Any) -> RowCountSpec | None:
    if raw is None:
        return None
    item = _mapping(raw, "row_count")
    _check_keys(item, required=set(), optional={"min", "max", "severity"}, where="row_count")
    lower, upper = item.get("min"), item.get("max")
    if lower is None and upper is None:
        raise ContractError("row_count: set min, max or both")
    for label, value in (("min", lower), ("max", upper)):
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            raise ContractError(f"row_count.{label}: expected a non-negative integer, got {value!r}")
    if lower is not None and upper is not None and lower > upper:
        raise ContractError("row_count: min is greater than max")
    return RowCountSpec(min=lower, max=upper, severity=_parse_severity(item.get("severity", "error"), "row_count"))


def _parse_freshness(raw: Any, columns: tuple[ColumnSpec, ...]) -> FreshnessSpec | None:
    if raw is None:
        return None
    item = _mapping(raw, "freshness")
    _check_keys(item, required={"column", "max_age_hours"}, optional={"severity"}, where="freshness")
    column = _typed(item["column"], str, "freshness.column")
    declared = {c.name: c.type for c in columns}
    if column not in declared:
        raise ContractError(f"freshness.column: '{column}' is not declared under columns")
    if declared[column] not in _TEMPORAL_TYPES:
        raise ContractError(f"freshness.column: '{column}' must have type date or datetime")
    return FreshnessSpec(
        column=column,
        max_age_hours=_positive_number(item["max_age_hours"], "freshness.max_age_hours"),
        severity=_parse_severity(item.get("severity", "error"), "freshness"),
    )


def _parse_drift(raw: Any) -> DriftSpec | None:
    if raw is None:
        return None
    item = _mapping(raw, "row_count_drift")
    _check_keys(item, required={"max_change_pct"}, optional={"severity"}, where="row_count_drift")
    return DriftSpec(
        max_change_pct=_positive_number(item["max_change_pct"], "row_count_drift.max_change_pct"),
        severity=_parse_severity(item.get("severity", "error"), "row_count_drift"),
    )


def to_utc(stamp: pd.Timestamp) -> pd.Timestamp:
    """Timestamps without a timezone are read as UTC."""
    return stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")


def _parse_severity(value: Any, where: str) -> str:
    if value not in SEVERITIES:
        raise ContractError(f"{where}.severity: must be one of {', '.join(SEVERITIES)}, got {value!r}")
    return value


def _positive_number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ContractError(f"{where}: expected a positive number, got {value!r}")
    return float(value)


def _mapping(value: Any, where: str) -> dict:
    if not isinstance(value, dict):
        raise ContractError(f"{where}: expected a mapping, got {type(value).__name__}")
    return value


def _typed(value: Any, expected: type, where: str) -> Any:
    if not isinstance(value, expected):
        raise ContractError(f"{where}: expected {expected.__name__}, got {value!r}")
    return value


def _check_keys(item: dict, required: set[str], optional: set[str], where: str) -> None:
    missing = sorted(required - item.keys())
    if missing:
        raise ContractError(f"{where}: missing required key(s): {', '.join(missing)}")
    unknown = sorted(str(k) for k in item.keys() - required - optional)
    if unknown:
        raise ContractError(f"{where}: unknown key(s): {', '.join(unknown)}")
