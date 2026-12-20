# data-contract-checker

A command line tool and Python library that checks a CSV or Parquet file against a data contract written in YAML. The contract lists the columns a file must have and the rules their values must follow. The tool prints which rules were broken, on which rows, and exits with a non-zero code so a CI job or a pipeline step can stop.

The problem it addresses: a pipeline can break without any code changing, because an upstream export changed. A column goes missing, a status code gets a new spelling, or the file arrives half the usual size. A contract file in the repository makes those expectations explicit and reviewable, and a check in CI catches the change before the data is loaded.

It is a small tool (about 1,100 lines of Python). Great Expectations, Soda and pandera cover far more ground. This one fits in a single YAML file per dataset and one command.

## How it works

### What it checks

| Check | Contract key | Scope |
| --- | --- | --- |
| Declared columns exist | `columns` | table |
| No undeclared columns | `allow_extra_columns: false` | table |
| Values fit the declared type | `type` (string, integer, float, boolean, date, datetime) | column |
| No nulls | `nullable: false` | column |
| No duplicates | `unique: true` | column |
| No duplicate combinations | `unique_keys` | several columns |
| Values within bounds | `min`, `max` (numbers, dates, datetimes) | column |
| Values from a fixed set | `allowed_values` (string, integer) | column |
| Values match a regular expression | `pattern` (string) | column |
| Row count within bounds | `row_count` | table |
| Newest timestamp is recent enough | `freshness` | table |
| Row count close to the previous run | `row_count_drift` | table |

A column, `row_count`, `freshness` and `row_count_drift` can each be set to `severity: warn`. For a column this applies to all of its rules. A warning is reported but does not fail the run unless `--strict` is passed. The column-presence, undeclared-column and `unique_keys` checks always count as errors.

A contract looks like this (shortened from [examples/contracts/orders.yml](examples/contracts/orders.yml)):

```yaml
name: orders
null_values: [""]
allow_extra_columns: false

columns:
  - name: order_id
    type: integer
    nullable: false
    unique: true
  - name: amount_eur
    type: float
    nullable: false
    min: 0
    max: 5000
  - name: status
    type: string
    nullable: false
    allowed_values: [placed, paid, shipped, cancelled, refunded]
  - name: created_at
    type: datetime
    nullable: false

row_count:
  min: 1
freshness:
  column: created_at
  max_age_hours: 24
row_count_drift:
  max_change_pct: 20
```

### Modules

The code is in `src/contract_checker/`, one module per step.

1. `contract.py` parses the YAML into frozen dataclasses. The parser is strict: an unknown key, a wrong value type or a rule that does not apply to the column type (a `pattern` on an integer, say) raises `ContractError`. A typo such as `nullabel: false` fails the run and is not ignored.
2. `io.py` reads the file with pandas. Every CSV cell is read as text and pandas' default null list ("NA", "null", "None" and so on) is switched off. Only the strings listed under `null_values` count as null. This way the checker decides whether `007` is a valid integer, and pandas does not guess. Parquet files keep their physical types.
3. `coercion.py` converts each column to its declared type and records which rows could not be converted. For text, surrounding spaces are stripped, an integer must match `[+-]?\d+` (so `1.0` is not an integer), `nan` and `inf` are not valid floats, and dates must be `YYYY-MM-DD` unless the column sets a `format`. For Parquet, the physical type is compared with the declared one. A whole-column mismatch (an `int64` column declared as string) is reported once, not once per row. The exception is a Parquet column stored as text or as Python objects: it is parsed cell by cell, the same way as a CSV column.
4. `checks.py` holds one function per check. Each returns a `CheckResult` with a status (pass, fail, skip), a message, the number of failing rows and a few example rows. A value that failed the type check is not reported again by the range, allowed-values or pattern check.
5. `runner.py` runs the checks a contract declares and downgrades failures to warnings where the contract says `severity: warn`.
6. `history.py` keeps a JSON file of past runs. The drift check compares the current row count with the last run recorded for the same contract name. The file is rewritten through a temporary file and `os.replace`, so an interrupted run cannot leave it half written.
7. `report.py` renders the result as text or JSON. `cli.py` maps it to an exit code.

Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | the file satisfies the contract |
| 1 | at least one check failed (or warned, with `--strict`) |
| 2 | the run could not happen: bad arguments, contract, data file or history file |

Timestamps without a UTC offset are read as UTC, in data and in contract bounds. Row numbers in the report are 1-based data rows; the CSV header line is not counted.

## How to run

Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Check a file:

```bash
dcc check examples/data/orders_day1.csv --contract examples/contracts/orders.yml
```

Options for `dcc check`:

| Option | Effect |
| --- | --- |
| `--contract`, `-c` | the YAML contract (required) |
| `--history FILE` | JSON file of past runs, read for the drift check and then appended to |
| `--now ISO8601` | reference time for the freshness check, default current UTC time |
| `--format text\|json` | report format |
| `--output`, `-o FILE` | write the report to a file |
| `--strict` | treat warnings as failures |
| `--quiet` | text report without the passing checks |
| `--max-examples N` | example rows shown per failed check, default 5 |

`dcc lint CONTRACT` checks that a contract file is well formed without reading any data.

From Python:

```python
import datetime as dt
from contract_checker import load_contract, read_table, validate

contract = load_contract("examples/contracts/orders.yml")
df = read_table("examples/data/orders_day2.csv", contract.null_values)
result = validate(df, contract, now=dt.datetime(2026, 12, 2, 6, 0, tzinfo=dt.timezone.utc))

print(result.passed())  # False
for r in result.results:
    if r.status == "fail":
        print(r.column, r.check, r.failed_rows)
```

`validate` takes any DataFrame, so it can also run inside a pipeline on data that never touched disk.

No API keys or environment variables are needed, so there is no `.env.example`.

### GitHub Actions

[examples/github-actions/data-contract.yml](examples/github-actions/data-contract.yml) is a workflow to copy into the repository that holds the data and the contract. It installs the tool, runs `dcc check` on pull requests that touch either file, and uploads the JSON report. The job fails on exit code 1 or 2. On exit code 2 no report is written, so there is nothing to upload.

Drift needs the history file from the previous run. In CI that file has to be stored somewhere between runs (a cache, an artifact or a bucket). The example workflow leaves drift out for that reason.

## Tests

```bash
pytest
```

101 tests, about 0.6 seconds on a laptop. They cover the contract parser (25 malformed contracts, each rejected with a specific message), type conversion for text and typed columns, every check including boundary cases, the history file, and the CLI end to end with its exit codes.

`scripts/make_sample_data.py` injects a known number of defects into `orders_day2.csv` and writes the counts to `examples/data/injected_defects.json`. `test_every_injected_defect_is_found` asserts that the checker reports exactly those counts and no other failures.

`ruff check .` and `ruff format --check .` pass. [.github/workflows/ci.yml](.github/workflows/ci.yml) runs lint, tests and one CLI call on Python 3.11 and 3.13.

## Results

Everything below was produced by the commands shown, on 20 December 2026, with Python 3.13.9, pandas 3.1.2 and pyarrow 26.0.1.

### Synthetic orders

The order files in `examples/data/` are synthetic. `scripts/make_sample_data.py` generates them from a fixed seed, and nothing in them comes from a real shop. Day 1 is 500 clean rows. Day 2 is 320 rows with defects injected on purpose, and it is older and shorter than day 1, so that freshness and drift also fail.

```text
$ dcc check examples/data/orders_day1.csv -c examples/contracts/orders.yml \
    --now 2026-12-02T06:00:00Z --history history.json --quiet
Contract: orders
File:     examples/data/orders_day1.csv (500 rows, 8 columns)

SKIP  (table)  row_count_drift  no previous run to compare with

24 checks: 23 passed, 0 failed, 0 warned, 1 skipped
Result: PASSED
```

Exit code 0. The Parquet copy of the same rows (`orders_day1.parquet`) gives the same summary.

```text
$ dcc check examples/data/orders_day2.csv -c examples/contracts/orders.yml \
    --now 2026-12-03T06:00:00Z --history history.json --quiet --max-examples 2
Contract: orders
File:     examples/data/orders_day2.csv (320 rows, 9 columns)

FAIL  (table)      no_extra_columns  undeclared column(s): internal_note
FAIL  order_id     unique            8 row(s) share 4 duplicated value(s)
        row 66: '100565'
        row 79: '100578'
        ... and 6 more
FAIL  customer_id  not_null          3 null value(s) (0.9% of 320 rows)
        row 12: null
        row 48: null
        ... and 1 more
FAIL  amount_eur   type              2 value(s) are not valid float
        row 8: 'N/A'
        row 120: 'N/A'
FAIL  amount_eur   range             5 value(s) are not between 0 and 5000
        row 103: '-60.25'
        row 123: '-53.06'
        ... and 3 more
FAIL  status       allowed_values    6 row(s) hold 1 value(s) outside the allowed set
        row 4: 'PAID'
        row 30: 'PAID'
        ... and 4 more
FAIL  country      pattern           3 value(s) do not match [A-Z]{2}
        row 190: 'ch'
        row 191: 'de'
        ... and 1 more
FAIL  created_at   type              2 value(s) are not valid datetime
        row 81: '01/12/2026 10:00'
        row 258: '01/12/2026 10:00'
FAIL  created_at   freshness         newest value 2026-12-01T11:59:20+00:00 is 42.0h old, limit 24h
FAIL  (table)      row_count_drift   320 rows vs 500 in the previous run (-36.0%, limit ±20%)

24 checks: 14 passed, 10 failed, 0 warned, 0 skipped
Result: FAILED
```

Exit code 1. The counts match `injected_defects.json`. Because the defects were planted by the generator script, this shows the checks work as specified. It says nothing about how often such defects occur in real exports.

### Palmer Penguins (real public data)

`scripts/download_penguins.py` downloads the Palmer Penguins CSV (344 rows, 15 KB, CC0) from the [palmerpenguins repository](https://github.com/allisonhorst/palmerpenguins). The data was collected by Dr. Kristen Gorman and the Palmer Station Antarctica LTER. The file is git-ignored; the script checks its SHA-256 against the copy downloaded on 19 December 2026.

[examples/contracts/penguins.yml](examples/contracts/penguins.yml) is written the way a consumer who wants complete measurements would write it, so the file is expected to fail where the source has gaps.

```text
$ python scripts/download_penguins.py
$ dcc check data/raw/penguins.csv -c examples/contracts/penguins.yml --quiet --max-examples 2
```

Result: 27 checks, 22 passed, 4 failed, 1 warned, exit code 1.

- Rows 4 and 272 have no value for `bill_length_mm`, `bill_depth_mm`, `flipper_length_mm` or `body_mass_g`. Those are the four failures.
- 11 rows (3.2%) have no `sex`. The contract marks that rule as `severity: warn`, so it is reported without failing the run.
- All type, range and allowed-values checks pass. The source writes missing values as `NA`, which the contract declares under `null_values`.

### Timing on a larger synthetic file

```text
$ python scripts/benchmark.py --rows 1000000
orders_1000000.csv: 57.7 MB, 1000000 rows, read 0.52s, validate 2.70s, 24 checks, passed=True
orders_1000000.parquet: 10.8 MB, 1000000 rows, read 0.05s, validate 0.71s, 24 checks, passed=True
```

One run on an Apple M3 Pro laptop with 18 GB of memory. It was not repeated or averaged, so read the numbers as an order of magnitude. CSV validation is slower because every column has to be parsed from text first. Peak memory was not measured.

## Not run yet

- The GitHub Actions workflows. Both `.github/workflows/ci.yml` and the example in `examples/github-actions/` are written but have never run on GitHub, because the repository has not been pushed. The same commands pass locally. To run them: push the repository, and for the example replace `OWNER` in the install line.
- Python 3.11 and 3.12. Everything ran on Python 3.13.9 only. The CI matrix includes 3.11, so the first push will show whether it works there.
- Linux and Windows. Everything ran on macOS.
- pandas 3.0 exactly. The minimum in `pyproject.toml` is 3.0, and the tests ran with 3.1.2.
- Files larger than memory. The largest file tried is the 1,000,000-row synthetic one above.

## Limitations

- The whole file is loaded into memory with pandas. There is no chunked or streaming mode.
- pandas 3 is required. On pandas 2.2.3 one test fails: a text column that mixes timestamps with and without a UTC offset is converted differently. The minimum is set to 3.0 with no workaround, which also means Python 3.11 or newer.
- CSV only in the plain comma-separated, UTF-8 form that `pandas.read_csv` reads by default. No option for other delimiters or encodings. Two header cells with the same name are not detected.
- Drift compares the row count with one previous run. It knows nothing about weekdays, seasons or trends, so a dataset that is normally smaller on Sundays will need a wide limit.
- Freshness uses the newest value in a timestamp column, not the file's modification time.
- Rules look at one column at a time, apart from `unique_keys`. There are no cross-column rules (`shipped_at >= created_at`), no foreign-key checks between files and no distribution checks (mean, quantiles).
- `allowed_values` works for string and integer columns only.
- The history file has no locking. Two runs that write to it at the same moment can lose one entry.
- A `date` column in a typed Parquet file is accepted if it holds timestamps; the time of day is not checked to be midnight.

## Next steps

- Read CSV in chunks so the per-row checks work on files larger than memory. Uniqueness is the hard part, since it needs the whole column.
- Cross-column rules, starting with comparisons between two columns.
- Drift against the median of the last N runs, with the weekday taken into account.
- A `dcc init` command that drafts a contract from an existing file, to be edited by hand.
- Publish to PyPI so the CI example can use `pip install data-contract-checker`.

## License

MIT, see [LICENSE](LICENSE).
