"""Verifier for the SPICE transient task.

Runs /app/tran.py on 20 netlists the agent has not seen and compares its
waveforms with ngspice's (dev/oracle.py), not with the reference simulator.
Every printed quantity must stay within 1% of its range of the ngspice
waveform at every output instant, allowing one output step of timing slack
(tests/check.py). Every circuit must pass.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from check import check  # noqa: E402

APP = Path(os.environ.get("APP_DIR", "/app"))
SIM = APP / "tran.py"
DATA = sorted((HERE / "data").glob("*.cir"))


@pytest.mark.parametrize("cir", DATA, ids=[c.stem for c in DATA])
def test_circuit(cir, tmp_path):
    assert SIM.exists(), "/app/tran.py does not exist"
    proc = subprocess.run([sys.executable, "-I", str(HERE / "sandbox.py"), str(SIM), str(cir)],
                          capture_output=True, text=True, timeout=300, cwd=tmp_path)
    assert proc.returncode == 0, f"tran.py exited with {proc.returncode}: {proc.stderr[-1500:]}"
    problem = check(proc.stdout, cir.with_suffix(".expected.csv").read_text())
    assert problem is None, problem


def test_data_present():
    assert len(DATA) == 20
