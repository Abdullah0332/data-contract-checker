from __future__ import annotations

import pandas as pd
import pytest

from contract_checker import ContractError, load_contract, parse_contract

from .conftest import EXAMPLES


def minimal(**column_overrides) -> dict:
    return {"name": "t", "columns": [{"name": "a", "type": "integer", **column_overrides}]}


def test_example_contracts_load():
    orders = load_contract(EXAMPLES / "contracts" / "orders.yml")
    assert orders.name == "orders"
    assert [c.name for c in orders.columns][:2] == ["order_id", "customer_id"]
    assert orders.column("order_id").unique is True
    assert orders.freshness.max_age_hours == 24
    assert orders.row_count_drift.max_change_pct == 20
    assert load_contract(EXAMPLES / "contracts" / "penguins.yml").null_values == ("", "NA")


def test_defaults():
    contract = parse_contract(minimal())
    column = contract.columns[0]
    assert (column.nullable, column.unique, column.severity) == (True, False, "error")
    assert contract.allow_extra_columns is True
    assert contract.null_values == ("",)
    assert contract.freshness is None and contract.row_count is None and contract.row_count_drift is None


def test_temporal_bounds_are_normalised_to_utc():
    doc = {"name": "t", "columns": [{"name": "d", "type": "datetime", "min": "2026-01-01T02:00:00+02:00"}]}
    assert parse_contract(doc).columns[0].min == pd.Timestamp("2026-01-01T00:00:00Z")


@pytest.mark.parametrize(
    ("doc", "fragment"),
    [
        ("just a string", "expected a mapping"),
        ({"columns": [{"name": "a", "type": "integer"}]}, "missing required key(s): name"),
        ({"name": "t", "columns": []}, "non-empty list"),
        ({"name": "t", "columns": [{"name": "a"}]}, "missing required key(s): type"),
        (minimal(nullabel=False), "unknown key(s): nullabel"),
        (minimal(type="int"), "type must be one of"),
        (minimal(nullable="no"), "expected bool"),
        (minimal(min="low"), "expected a number"),
        (minimal(min=5, max=1), "min is greater than max"),
        (minimal(pattern="x+"), "pattern is only supported for string"),
        (minimal(format="%Y"), "format is only supported for date"),
        (minimal(allowed_values=[1, "two"]), "not a valid integer"),
        (minimal(severity="fatal"), "severity"),
        ({"name": "t", "columns": [{"name": "s", "type": "string", "pattern": "("}]}, "invalid regular expression"),
        ({"name": "t", "columns": [{"name": "s", "type": "string", "min": 1}]}, "min/max are only supported"),
        ({"name": "t", "columns": [{"name": "f", "type": "float", "allowed_values": [1.5]}]}, "allowed_values is only"),
        (
            {"name": "t", "columns": [{"name": "a", "type": "integer"}, {"name": "a", "type": "string"}]},
            "declared more than once: a",
        ),
        ({**minimal(), "unique_keys": [["a", "missing"]]}, "unknown column(s): missing"),
        ({**minimal(), "unique_keys": [["a"]]}, "two or more column names"),
        ({**minimal(), "row_count": {}}, "set min, max or both"),
        ({**minimal(), "row_count": {"min": -1}}, "non-negative integer"),
        ({**minimal(), "freshness": {"column": "a", "max_age_hours": 1}}, "must have type date or datetime"),
        ({**minimal(), "freshness": {"column": "zzz", "max_age_hours": 1}}, "is not declared"),
        ({**minimal(), "row_count_drift": {"max_change_pct": 0}}, "expected a positive number"),
        ({**minimal(), "extra": 1}, "unknown key(s): extra"),
    ],
)
def test_invalid_contracts_are_rejected(doc, fragment):
    with pytest.raises(ContractError) as excinfo:
        parse_contract(doc)
    assert fragment in str(excinfo.value)


def test_missing_and_malformed_files(tmp_path):
    with pytest.raises(ContractError, match="cannot read contract"):
        load_contract(tmp_path / "nope.yml")
    broken = tmp_path / "broken.yml"
    broken.write_text("name: [unclosed", encoding="utf-8")
    with pytest.raises(ContractError, match="not valid YAML"):
        load_contract(broken)
