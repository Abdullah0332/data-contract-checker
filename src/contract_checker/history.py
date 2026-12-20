"""A small JSON file that remembers past runs, so row counts can be compared."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


class HistoryError(ValueError):
    """The history file exists but cannot be used."""


def load_runs(path: str | Path) -> list[dict[str, Any]]:
    path = Path(path)
    if not path.exists():
        return []
    try:
        runs = json.loads(path.read_text(encoding="utf-8"))["runs"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HistoryError(f"history file {path} is not readable: {exc}") from exc
    if not isinstance(runs, list):
        raise HistoryError(f"history file {path}: 'runs' must be a list")
    return runs


def previous_row_count(path: str | Path, contract_name: str) -> int | None:
    """Row count of the most recent run recorded for this contract, if any."""
    for run in reversed(load_runs(path)):
        if not isinstance(run, dict):
            raise HistoryError(f"history file {path}: every run must be an object")
        if run.get("contract") == contract_name:
            count = run.get("row_count")
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise HistoryError(f"history file {path}: run for '{contract_name}' has no usable row_count")
            return count
    return None


def append_run(path: str | Path, run: dict[str, Any]) -> None:
    path = Path(path)
    runs = load_runs(path) + [run]
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write to a temporary file first so an interrupted run cannot leave half a history file.
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps({"runs": runs}, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
