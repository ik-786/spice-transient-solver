"""Builds the expected waveforms of the example and hidden netlists with ngspice.

    python dev/make_data.py          # writes environment/app/examples/*.expected.csv and tests/data
    python dev/make_data.py --check  # reruns ngspice and fails if a waveform moved

The hidden netlists live in dev/circuits and are copied to tests/data next to
their expected waveforms. The expected waveforms come from ngspice 42
(dev/oracle.py); the reference simulator plays no part. --check allows 1e-6 of a
waveform's range between runs, since ngspice's last digits can depend on the
platform's floating point library.
"""

from __future__ import annotations

import argparse
import csv
import io
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import oracle  # noqa: E402

EXAMPLES = ROOT / "environment" / "app" / "examples"
HIDDEN = ROOT / "tests" / "data"


def _rows(text):
    r = list(csv.reader(io.StringIO(text)))
    return r[0], [[float(x) for x in row] for row in r[1:] if row]


def _same(a: str, b: str) -> bool:
    ha, ra = _rows(a)
    hb, rb = _rows(b)
    if ha != hb or len(ra) != len(rb):
        return False
    for j in range(len(ha)):
        col_a = [r[j] for r in ra]
        span = (max(col_a) - min(col_a)) or max(abs(v) for v in col_a) or 1.0
        if any(abs(x[j] - y[j]) > 1e-6 * span for x, y in zip(ra, rb)):
            return False
    return True


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--check", action="store_true")
    a = p.parse_args()
    jobs = [(c, EXAMPLES) for c in sorted(EXAMPLES.glob("*.cir"))]
    jobs += [(c, HIDDEN) for c in sorted((HERE / "circuits").glob("*.cir"))]
    if not a.check:
        HIDDEN.mkdir(parents=True, exist_ok=True)
        for old in HIDDEN.glob("*"):
            old.unlink()
    bad = []
    for cir, dest in jobs:
        out = oracle.run(cir.read_text())
        target = dest / (cir.stem + ".expected.csv")
        if a.check:
            if not target.exists() or not _same(target.read_text(), out):
                bad.append(target.name)
            if dest is HIDDEN and (dest / cir.name).read_text() != cir.read_text():
                bad.append(cir.name)
        else:
            if dest is HIDDEN:
                shutil.copy(cir, dest / cir.name)
            target.write_text(out)
    if a.check:
        if bad:
            print("not reproducible:", *bad, sep="\n  ")
            return 1
        print(f"{len(jobs)} waveforms reproduce with ngspice")
        return 0
    print(f"wrote {len(jobs)} expected waveforms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
