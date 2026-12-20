"""Result objects shared by the checks, the runner and the reports."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

PASS, FAIL, WARN, SKIP = "pass", "fail", "warn", "skip"


@dataclass(frozen=True)
class Example:
    row: int  # 1-based data row; the header line of a CSV is not counted
    value: Any


@dataclass(frozen=True)
class CheckResult:
    check: str
    column: str | None  # None for checks that apply to the whole table
    status: str
    message: str
    failed_rows: int = 0
    examples: tuple[Example, ...] = ()


@dataclass
class ValidationResult:
    contract: str
    row_count: int
    column_count: int
    results: list[CheckResult] = field(default_factory=list)

    def count(self, status: str) -> int:
        return sum(1 for r in self.results if r.status == status)

    def passed(self, strict: bool = False) -> bool:
        """True when no check failed. With strict=True, warnings also count as failures."""
        if self.count(FAIL):
            return False
        return not (strict and self.count(WARN))
