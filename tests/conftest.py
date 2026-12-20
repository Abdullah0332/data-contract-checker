from __future__ import annotations

from pathlib import Path

import pytest

from contract_checker import parse_contract

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


@pytest.fixture
def make_contract():
    def _make(columns: list[dict], **top_level):
        return parse_contract({"name": "test", "columns": columns, **top_level})

    return _make


def by_check(result, check: str, column: str | None = None):
    matches = [r for r in result.results if r.check == check and r.column == column]
    assert len(matches) == 1, f"expected one {check}/{column} result, found {len(matches)}"
    return matches[0]
