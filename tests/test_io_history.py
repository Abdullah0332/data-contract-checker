from __future__ import annotations

import json

import pandas as pd
import pytest

from contract_checker import DataFileError, history, read_table


def test_csv_is_read_as_text_with_only_declared_nulls(tmp_path):
    path = tmp_path / "t.csv"
    path.write_text("a,b\n001,NA\n,null\n", encoding="utf-8")

    default = read_table(path)
    assert default["a"].tolist()[0] == "001"
    assert pd.isna(default["a"].iloc[1])
    assert default["b"].tolist() == ["NA", "null"]

    with_na = read_table(path, null_values=("", "NA"))
    assert pd.isna(with_na["b"].iloc[0]) and with_na["b"].iloc[1] == "null"


def test_gzipped_csv(tmp_path):
    path = tmp_path / "t.csv.gz"
    pd.DataFrame({"a": [1, 2]}).to_csv(path, index=False)
    assert read_table(path)["a"].tolist() == ["1", "2"]


def test_parquet_keeps_physical_types(tmp_path):
    path = tmp_path / "t.parquet"
    pd.DataFrame({"n": [1, 2], "x": [0.5, 1.5]}).to_parquet(path, index=False)
    df = read_table(path)
    assert str(df["n"].dtype) == "int64" and str(df["x"].dtype) == "float64"


def test_read_errors(tmp_path):
    with pytest.raises(DataFileError, match="not found"):
        read_table(tmp_path / "missing.csv")
    other = tmp_path / "t.xlsx"
    other.write_text("x", encoding="utf-8")
    with pytest.raises(DataFileError, match="unsupported file type"):
        read_table(other)
    empty = tmp_path / "empty.csv"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(DataFileError, match="cannot read"):
        read_table(empty)
    fake = tmp_path / "fake.parquet"
    fake.write_text("not parquet", encoding="utf-8")
    with pytest.raises(DataFileError, match="cannot read"):
        read_table(fake)


def test_history_round_trip(tmp_path):
    path = tmp_path / "nested" / "history.json"
    assert history.previous_row_count(path, "orders") is None

    history.append_run(path, {"contract": "orders", "row_count": 100})
    history.append_run(path, {"contract": "users", "row_count": 7})
    history.append_run(path, {"contract": "orders", "row_count": 120})

    assert history.previous_row_count(path, "orders") == 120
    assert history.previous_row_count(path, "users") == 7
    assert history.previous_row_count(path, "unknown") is None
    assert len(json.loads(path.read_text())["runs"]) == 3
    assert not path.with_suffix(".json.tmp").exists()


def test_corrupt_history_is_an_error_not_a_silent_reset(tmp_path):
    path = tmp_path / "history.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(history.HistoryError):
        history.load_runs(path)
    path.write_text('{"runs": {}}', encoding="utf-8")
    with pytest.raises(history.HistoryError):
        history.append_run(path, {"contract": "orders", "row_count": 1})
    path.write_text('{"runs": [{"contract": "orders", "row_count": "many"}]}', encoding="utf-8")
    with pytest.raises(history.HistoryError, match="no usable row_count"):
        history.previous_row_count(path, "orders")
