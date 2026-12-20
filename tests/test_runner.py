from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest

from contract_checker import validate

from .conftest import by_check

NOW = dt.datetime(2026, 12, 2, 6, 0, tzinfo=dt.UTC)


def frame(**columns) -> pd.DataFrame:
    return pd.DataFrame({name: pd.Series(values, dtype="object") for name, values in columns.items()})


def test_clean_table_passes(make_contract):
    contract = make_contract(
        [
            {"name": "id", "type": "integer", "nullable": False, "unique": True},
            {"name": "price", "type": "float", "min": 0},
        ]
    )
    result = validate(frame(id=["1", "2"], price=["9.5", None]), contract)
    assert result.passed()
    assert {r.status for r in result.results} == {"pass"}
    assert (result.row_count, result.column_count) == (2, 2)


def test_missing_column_fails_and_its_checks_do_not_run(make_contract):
    contract = make_contract([{"name": "id", "type": "integer"}, {"name": "gone", "type": "string", "nullable": False}])
    result = validate(frame(id=["1"]), contract)
    assert by_check(result, "columns_present").status == "fail"
    assert "gone" in by_check(result, "columns_present").message
    assert not [r for r in result.results if r.column == "gone"]


def test_extra_columns_only_fail_when_disallowed(make_contract):
    columns = [{"name": "id", "type": "integer"}]
    df = frame(id=["1"], surprise=["x"])
    assert validate(df, make_contract(columns)).passed()
    result = validate(df, make_contract(columns, allow_extra_columns=False))
    assert by_check(result, "no_extra_columns").status == "fail"
    assert "surprise" in by_check(result, "no_extra_columns").message


def test_type_failure_reports_rows_and_values(make_contract):
    result = validate(frame(n=["1", "x", "3", "y"]), make_contract([{"name": "n", "type": "integer"}]))
    outcome = by_check(result, "type", "n")
    assert (outcome.status, outcome.failed_rows) == ("fail", 2)
    assert [(e.row, e.value) for e in outcome.examples] == [(2, "x"), (4, "y")]


def test_max_examples_limits_the_sample_not_the_count(make_contract):
    contract = make_contract([{"name": "n", "type": "integer"}])
    outcome = by_check(validate(frame(n=["x"] * 10), contract, max_examples=3), "type", "n")
    assert (outcome.failed_rows, len(outcome.examples)) == (10, 3)


def test_not_null(make_contract):
    contract = make_contract([{"name": "n", "type": "integer", "nullable": False}])
    outcome = by_check(validate(frame(n=["1", None, None]), contract), "not_null", "n")
    assert (outcome.status, outcome.failed_rows) == ("fail", 2)
    assert outcome.examples[0].value is None


def test_nullable_column_has_no_not_null_check(make_contract):
    result = validate(frame(n=[None]), make_contract([{"name": "n", "type": "integer"}]))
    assert not [r for r in result.results if r.check == "not_null"]


def test_unique_ignores_nulls(make_contract):
    contract = make_contract([{"name": "k", "type": "string", "unique": True}])
    outcome = by_check(validate(frame(k=["a", "b", "a", None, None]), contract), "unique", "k")
    assert (outcome.status, outcome.failed_rows) == ("fail", 2)
    assert [e.row for e in outcome.examples] == [1, 3]


def test_range_bounds_are_inclusive(make_contract):
    contract = make_contract([{"name": "x", "type": "float", "min": 0, "max": 10}])
    outcome = by_check(validate(frame(x=["0", "10", "-0.1", "10.5", None]), contract), "range", "x")
    assert [e.value for e in outcome.examples] == ["-0.1", "10.5"]


def test_range_on_dates(make_contract):
    contract = make_contract([{"name": "d", "type": "date", "min": "2026-01-01", "max": "2026-12-31"}])
    outcome = by_check(validate(frame(d=["2026-06-01", "2025-12-31", "2027-01-01"]), contract), "range", "d")
    assert [e.row for e in outcome.examples] == [2, 3]


def test_unparseable_value_is_a_type_failure_not_a_range_failure(make_contract):
    contract = make_contract([{"name": "x", "type": "float", "min": 0}])
    result = validate(frame(x=["oops"]), contract)
    assert by_check(result, "type", "x").status == "fail"
    assert by_check(result, "range", "x").status == "pass"


def test_allowed_values_for_strings_and_integers(make_contract):
    contract = make_contract(
        [
            {"name": "s", "type": "string", "allowed_values": ["a", "b"]},
            {"name": "n", "type": "integer", "allowed_values": [1, 2]},
        ]
    )
    result = validate(frame(s=["a", "B", None], n=["1", "3", None]), contract)
    assert [e.value for e in by_check(result, "allowed_values", "s").examples] == ["B"]
    assert [e.value for e in by_check(result, "allowed_values", "n").examples] == ["3"]


def test_pattern_must_match_the_whole_value(make_contract):
    contract = make_contract([{"name": "c", "type": "string", "pattern": "[A-Z]{2}"}])
    outcome = by_check(validate(frame(c=["DE", "de", "DEU", None]), contract), "pattern", "c")
    assert [e.value for e in outcome.examples] == ["de", "DEU"]


def test_composite_unique_key(make_contract):
    contract = make_contract(
        [{"name": "a", "type": "string"}, {"name": "b", "type": "string"}], unique_keys=[["a", "b"]]
    )
    df = frame(a=["x", "x", "x", "y", None, None], b=["1", "2", "1", "1", "9", "9"])
    outcome = by_check(validate(df, contract), "unique_key", "a, b")
    assert (outcome.status, outcome.failed_rows) == ("fail", 2)
    assert [(e.row, e.value) for e in outcome.examples] == [(1, "x | 1"), (3, "x | 1")]


def test_row_count_bounds(make_contract):
    columns = [{"name": "a", "type": "string"}]
    df = frame(a=["x", "y"])
    assert by_check(validate(df, make_contract(columns, row_count={"min": 2, "max": 2})), "row_count").status == "pass"
    assert by_check(validate(df, make_contract(columns, row_count={"min": 3})), "row_count").status == "fail"
    assert by_check(validate(df, make_contract(columns, row_count={"max": 1})), "row_count").status == "fail"


@pytest.mark.parametrize(("newest", "status"), [("2026-12-01T06:00:00Z", "pass"), ("2026-12-01T05:59:59Z", "fail")])
def test_freshness_boundary(make_contract, newest, status):
    contract = make_contract([{"name": "ts", "type": "datetime"}], freshness={"column": "ts", "max_age_hours": 24})
    result = validate(frame(ts=["2026-11-01T00:00:00Z", newest]), contract, now=NOW)
    assert by_check(result, "freshness", "ts").status == status


def test_freshness_without_usable_timestamps(make_contract):
    contract = make_contract([{"name": "ts", "type": "datetime"}], freshness={"column": "ts", "max_age_hours": 24})
    assert by_check(validate(frame(ts=["bad", None]), contract, now=NOW), "freshness", "ts").status == "fail"
    assert by_check(validate(frame(other=["x"]), contract, now=NOW), "freshness", "ts").status == "skip"


@pytest.mark.parametrize(
    ("previous", "rows", "status"),
    [
        (None, 10, "skip"),
        (10, 10, "pass"),
        (10, 12, "pass"),
        (10, 13, "fail"),
        (10, 7, "fail"),
        (0, 0, "pass"),
        (0, 5, "fail"),
    ],
)
def test_row_count_drift(make_contract, previous, rows, status):
    contract = make_contract([{"name": "a", "type": "string"}], row_count_drift={"max_change_pct": 20})
    result = validate(frame(a=["x"] * rows), contract, previous_row_count=previous)
    assert by_check(result, "row_count_drift").status == status


def test_warn_severity_does_not_fail_unless_strict(make_contract):
    contract = make_contract([{"name": "n", "type": "integer", "nullable": False, "severity": "warn"}])
    result = validate(frame(n=[None]), contract)
    assert by_check(result, "not_null", "n").status == "warn"
    assert result.passed() is True
    assert result.passed(strict=True) is False


def test_wrong_physical_type_is_one_failure_and_skips_value_checks(make_contract):
    contract = make_contract([{"name": "n", "type": "string", "pattern": "x+"}])
    result = validate(pd.DataFrame({"n": [1, 2, 3]}), contract)
    outcome = by_check(result, "type", "n")
    assert (outcome.status, outcome.failed_rows) == ("fail", 3)
    assert "int64" in outcome.message
    assert not [r for r in result.results if r.check == "pattern"]


def test_non_default_index_still_reports_positions(make_contract):
    df = frame(n=["1", "x"]).set_index(pd.Index([100, 200]))
    outcome = by_check(validate(df, make_contract([{"name": "n", "type": "integer"}])), "type", "n")
    assert outcome.examples[0].row == 2


def test_empty_table(make_contract):
    contract = make_contract(
        [{"name": "n", "type": "integer", "nullable": False, "unique": True, "min": 0}], row_count={"min": 1}
    )
    result = validate(frame(n=[]), contract)
    assert by_check(result, "row_count").status == "fail"
    assert by_check(result, "type", "n").status == "pass"
