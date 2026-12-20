"""Render a ValidationResult as plain text for people or JSON for machines."""

from __future__ import annotations

import json
from dataclasses import asdict

from .result import FAIL, PASS, SKIP, WARN, ValidationResult

_LABELS = {PASS: "PASS", FAIL: "FAIL", WARN: "WARN", SKIP: "SKIP"}


def to_text(result: ValidationResult, *, source: str, strict: bool = False, quiet: bool = False) -> str:
    """Text report. With quiet=True, passing checks are left out."""
    shown = [r for r in result.results if not (quiet and r.status == PASS)]
    targets = [r.column or "(table)" for r in shown]
    target_width = max((len(t) for t in targets), default=0)
    check_width = max((len(r.check) for r in shown), default=0)

    lines = [
        f"Contract: {result.contract}",
        f"File:     {source} ({result.row_count} rows, {result.column_count} columns)",
        "",
    ]
    for item, target in zip(shown, targets, strict=True):
        lines.append(f"{_LABELS[item.status]}  {target:<{target_width}}  {item.check:<{check_width}}  {item.message}")
        for example in item.examples:
            value = "null" if example.value is None else repr(example.value)
            lines.append(f"        row {example.row}: {value}")
        hidden = item.failed_rows - len(item.examples)
        if item.examples and hidden > 0:
            lines.append(f"        ... and {hidden} more")
    if shown:
        lines.append("")

    lines.append(
        f"{len(result.results)} checks: {result.count(PASS)} passed, {result.count(FAIL)} failed, "
        f"{result.count(WARN)} warned, {result.count(SKIP)} skipped"
    )
    lines.append(f"Result: {'PASSED' if result.passed(strict) else 'FAILED'}")
    return "\n".join(lines) + "\n"


def to_json(result: ValidationResult, *, source: str, strict: bool = False) -> str:
    payload = {
        "contract": result.contract,
        "file": source,
        "row_count": result.row_count,
        "column_count": result.column_count,
        "passed": result.passed(strict),
        "summary": {status: result.count(status) for status in (PASS, FAIL, WARN, SKIP)},
        "results": [asdict(r) for r in result.results],
    }
    return json.dumps(payload, indent=2) + "\n"
