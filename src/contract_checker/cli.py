"""Command line interface. Exit codes: 0 passed, 1 a check failed, 2 the run could not happen."""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

from . import __version__, history, report
from .contract import ContractError, load_contract
from .io import DataFileError, read_table
from .runner import validate

EXIT_OK, EXIT_VIOLATIONS, EXIT_USAGE = 0, 1, 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dcc", description="Validate CSV/Parquet files against a YAML data contract.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("check", help="validate a data file against a contract")
    check.add_argument("data", type=Path, help="CSV or Parquet file")
    check.add_argument("--contract", "-c", type=Path, required=True, help="YAML contract file")
    check.add_argument(
        "--history", type=Path, help="JSON file of past runs; read for the drift check, then appended to"
    )
    check.add_argument(
        "--now", type=_parse_now, help="reference time for the freshness check, ISO 8601 (default: current UTC time)"
    )
    check.add_argument("--format", choices=("text", "json"), default="text", help="report format (default: text)")
    check.add_argument("--output", "-o", type=Path, help="write the report to this file instead of stdout")
    check.add_argument("--strict", action="store_true", help="treat warnings as failures")
    check.add_argument("--quiet", action="store_true", help="text report: hide passing checks")
    check.add_argument(
        "--max-examples", type=_non_negative_int, default=5, help="example rows shown per failed check (default: 5)"
    )

    lint = commands.add_parser("lint", help="check that a contract file is well formed, without reading any data")
    lint.add_argument("contract", type=Path, help="YAML contract file")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "lint":
            contract = load_contract(args.contract)
            print(f"{args.contract}: ok ({len(contract.columns)} columns)")
            return EXIT_OK
        return _run_check(args)
    except (ContractError, DataFileError, history.HistoryError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE


def _run_check(args: argparse.Namespace) -> int:
    contract = load_contract(args.contract)
    df = read_table(args.data, contract.null_values)
    now = args.now or dt.datetime.now(dt.UTC)

    previous = history.previous_row_count(args.history, contract.name) if args.history else None
    result = validate(df, contract, now=now, previous_row_count=previous, max_examples=args.max_examples)
    passed = result.passed(args.strict)

    if args.history:
        history.append_run(
            args.history,
            {
                "contract": contract.name,
                "file": str(args.data),
                "checked_at": now.isoformat(),
                "row_count": result.row_count,
                "status": "passed" if passed else "failed",
            },
        )

    if args.format == "json":
        text = report.to_json(result, source=str(args.data), strict=args.strict)
    else:
        text = report.to_text(result, source=str(args.data), strict=args.strict, quiet=args.quiet)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
        print(f"report written to {args.output}: {'PASSED' if passed else 'FAILED'}")
    else:
        sys.stdout.write(text)
    return EXIT_OK if passed else EXIT_VIOLATIONS


def _non_negative_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an integer: {value!r}") from exc
    if number < 0:
        raise argparse.ArgumentTypeError("must be 0 or greater")
    return number


def _parse_now(value: str) -> dt.datetime:
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an ISO 8601 datetime: {value!r}") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.UTC)


if __name__ == "__main__":
    sys.exit(main())
