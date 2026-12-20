from __future__ import annotations

import json
import subprocess
import sys

import pytest

from contract_checker.cli import EXIT_OK, EXIT_USAGE, EXIT_VIOLATIONS, main

from .conftest import EXAMPLES

CONTRACT = str(EXAMPLES / "contracts" / "orders.yml")
DAY1_CSV = str(EXAMPLES / "data" / "orders_day1.csv")
DAY1_PARQUET = str(EXAMPLES / "data" / "orders_day1.parquet")
DAY2_CSV = str(EXAMPLES / "data" / "orders_day2.csv")
DAY1_NOW = "2026-12-02T06:00:00Z"
DAY2_NOW = "2026-12-03T06:00:00Z"


def run_json(capsys, *argv: str) -> tuple[int, dict]:
    code = main(["check", *argv, "--format", "json"])
    return code, json.loads(capsys.readouterr().out)


def failures(report: dict) -> dict[tuple[str, str | None], dict]:
    return {(r["check"], r["column"]): r for r in report["results"] if r["status"] == "fail"}


@pytest.mark.parametrize("data", [DAY1_CSV, DAY1_PARQUET])
def test_clean_file_passes(capsys, data):
    code, report = run_json(capsys, data, "-c", CONTRACT, "--now", DAY1_NOW)
    assert code == EXIT_OK
    assert report["passed"] is True
    assert report["row_count"] == 500
    assert report["summary"] == {"pass": 23, "fail": 0, "warn": 0, "skip": 1}  # drift is skipped without history


def test_every_injected_defect_is_found(capsys):
    injected = json.loads((EXAMPLES / "data" / "injected_defects.json").read_text())
    code, report = run_json(capsys, DAY2_CSV, "-c", CONTRACT, "--now", DAY1_NOW)
    failed = failures(report)

    assert code == EXIT_VIOLATIONS
    # Each duplicated id is counted on both rows that carry it.
    assert failed["unique", "order_id"]["failed_rows"] == 2 * injected["duplicate_order_id"]
    assert failed["not_null", "customer_id"]["failed_rows"] == injected["null_customer_id"]
    assert failed["range", "amount_eur"]["failed_rows"] == injected["negative_amount"]
    assert failed["type", "amount_eur"]["failed_rows"] == injected["non_numeric_amount"]
    assert failed["allowed_values", "status"]["failed_rows"] == injected["unknown_status"]
    assert failed["pattern", "country"]["failed_rows"] == injected["lowercase_country"]
    assert failed["type", "created_at"]["failed_rows"] == injected["malformed_created_at"]
    assert "internal_note" in failed["no_extra_columns", None]["message"]
    # Nothing else fails: with this --now the file is fresh, and there is no history for drift.
    assert len(failed) == 8


def test_history_drives_the_drift_check(capsys, tmp_path):
    history_file = str(tmp_path / "history.json")

    code, report = run_json(capsys, DAY1_CSV, "-c", CONTRACT, "--now", DAY1_NOW, "--history", history_file)
    assert code == EXIT_OK
    assert report["summary"]["skip"] == 1

    code, report = run_json(capsys, DAY2_CSV, "-c", CONTRACT, "--now", DAY2_NOW, "--history", history_file)
    failed = failures(report)
    assert code == EXIT_VIOLATIONS
    assert "320 rows vs 500" in failed["row_count_drift", None]["message"]
    assert "42.0h old" in failed["freshness", "created_at"]["message"]

    runs = json.loads((tmp_path / "history.json").read_text())["runs"]
    assert [(r["row_count"], r["status"]) for r in runs] == [(500, "passed"), (320, "failed")]


def test_text_report(capsys):
    code = main(["check", DAY2_CSV, "-c", CONTRACT, "--now", DAY1_NOW, "--quiet", "--max-examples", "1"])
    out = capsys.readouterr().out
    assert code == EXIT_VIOLATIONS
    assert "FAIL  amount_eur   type" in out
    assert "row 8: 'N/A'" in out
    assert "... and 1 more" in out
    assert "PASS" not in out
    assert out.rstrip().endswith("Result: FAILED")


def test_output_file(capsys, tmp_path):
    target = tmp_path / "reports" / "orders.json"
    code = main(["check", DAY1_CSV, "-c", CONTRACT, "--now", DAY1_NOW, "--format", "json", "-o", str(target)])
    assert code == EXIT_OK
    assert json.loads(target.read_text())["passed"] is True
    assert "PASSED" in capsys.readouterr().out


def test_strict_turns_warnings_into_a_failure(capsys, tmp_path):
    contract = tmp_path / "c.yml"
    contract.write_text(
        "name: t\ncolumns:\n  - {name: a, type: integer, nullable: false, severity: warn}\n", encoding="utf-8"
    )
    data = tmp_path / "d.csv"
    data.write_text("a,b\n1,x\n,y\n", encoding="utf-8")

    assert main(["check", str(data), "-c", str(contract)]) == EXIT_OK
    assert "WARN  a" in capsys.readouterr().out
    assert main(["check", str(data), "-c", str(contract), "--strict"]) == EXIT_VIOLATIONS


def test_usage_errors_exit_with_2(capsys, tmp_path):
    assert main(["check", str(tmp_path / "missing.csv"), "-c", CONTRACT]) == EXIT_USAGE
    assert "data file not found" in capsys.readouterr().err

    bad_contract = tmp_path / "bad.yml"
    bad_contract.write_text("name: t\ncolumns:\n  - {name: a, type: text}\n", encoding="utf-8")
    assert main(["check", DAY1_CSV, "-c", str(bad_contract)]) == EXIT_USAGE
    assert "type must be one of" in capsys.readouterr().err

    with pytest.raises(SystemExit) as excinfo:
        main(["check", DAY1_CSV, "-c", CONTRACT, "--now", "tomorrow"])
    assert excinfo.value.code == EXIT_USAGE

    with pytest.raises(SystemExit) as excinfo:
        main(["check", DAY1_CSV, "-c", CONTRACT, "--max-examples", "-1"])
    assert excinfo.value.code == EXIT_USAGE


def test_lint(capsys, tmp_path):
    assert main(["lint", CONTRACT]) == EXIT_OK
    assert "ok (8 columns)" in capsys.readouterr().out
    assert main(["lint", str(tmp_path / "missing.yml")]) == EXIT_USAGE


def test_module_entry_point_sets_the_process_exit_code():
    command = [sys.executable, "-m", "contract_checker", "check", DAY2_CSV, "-c", CONTRACT, "--now", DAY1_NOW]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    assert completed.returncode == EXIT_VIOLATIONS
    assert "Result: FAILED" in completed.stdout
