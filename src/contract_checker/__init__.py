"""Validate CSV/Parquet files against a YAML data contract."""

from .contract import Contract, ContractError, load_contract, parse_contract
from .io import DataFileError, read_table
from .result import CheckResult, ValidationResult
from .runner import validate

__version__ = "0.1.0"

__all__ = [
    "CheckResult",
    "Contract",
    "ContractError",
    "DataFileError",
    "ValidationResult",
    "__version__",
    "load_contract",
    "parse_contract",
    "read_table",
    "validate",
]
