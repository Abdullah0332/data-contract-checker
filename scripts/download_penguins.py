"""Download the Palmer Penguins CSV (real public data, about 15 KB, CC0 licence) to data/raw/penguins.csv."""

from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

URL = "https://raw.githubusercontent.com/allisonhorst/palmerpenguins/main/inst/extdata/penguins.csv"
TARGET = Path(__file__).resolve().parents[1] / "data" / "raw" / "penguins.csv"
# SHA-256 of the file as downloaded on 2026-12-19; a different hash means upstream changed it.
EXPECTED_SHA256 = "f204db2c753b0937caac3cb35258562c14f073e4bbc76be24b4c51ce22767a93"


def main() -> int:
    request = urllib.request.Request(URL, headers={"User-Agent": "data-contract-checker-example"})
    with urllib.request.urlopen(request, timeout=30) as response:
        content = response.read()

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_bytes(content)
    print(f"saved {len(content)} bytes to {TARGET}")

    digest = hashlib.sha256(content).hexdigest()
    if digest != EXPECTED_SHA256:
        print(f"warning: sha256 is {digest}, expected {EXPECTED_SHA256}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
