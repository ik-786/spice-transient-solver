"""Runs a netlist through ngspice and writes the expected waveforms.

    python dev/oracle.py NETLIST > expected.csv

The .tran and .print lines of the netlist are replaced by an ngspice control
block that runs the same transient with tolerances ten times tighter than ngspice's defaults (reltol 1e-5) and a maximum step of
TSTEP/50, interpolates onto multiples of TSTEP (linearize) and writes the
.print quantities. The expected output of every hidden circuit comes from here:
ngspice, not the reference simulator.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "solution"))


def run(netlist: str) -> str:
    import tran as ref  # only for the netlist reader: .tran values and .print list
    net = ref.Netlist(netlist)
    tr = net.tran
    body = []
    for ln in netlist.replace("\r\n", "\n").split("\n"):
        low = ln.strip().lower()
        if low.startswith(".tran") or low.startswith(".print") or low.startswith(".end") and not low.startswith(".ends"):
            continue
        body.append(ln)
    names = [f"{k}({','.join(a)})" for k, a in net.prints]
    # ngspice vectors: v(a,b) is written as the expression v(a)-v(b)
    exprs = [f"v({a[0]})-v({a[1]})" if k == "v" and len(a) == 2 else f"{k}({a[0]})" for k, a in net.prints]
    tmax = tr["tstep"] / 50 if tr["tmax"] is None else min(tr["tmax"], tr["tstep"] / 50)
    ctrl = [
        ".control",
        "set filetype=ascii",
        "set wr_singlescale",
        "set wr_vecnames",
        "set numdgt=12",
        "option reltol=1e-5 abstol=1e-13 vntol=1e-8 itl4=200",
        f"tran {tr['tstep']!r} {tr['tstop']!r} 0 {tmax!r}" + (" uic" if tr["uic"] else ""),
        "linearize",
        "wrdata out.txt " + " ".join(exprs),
        "quit",
        ".endc",
        ".end",
    ]
    with tempfile.TemporaryDirectory() as tmp:
        cir = Path(tmp) / "c.cir"
        cir.write_text("\n".join(body + ctrl) + "\n")
        p = subprocess.run(["ngspice", "-b", str(cir)], cwd=tmp, capture_output=True, text=True, timeout=600)
        out = Path(tmp) / "out.txt"
        if "aborted" in p.stderr or "Timestep too small" in p.stderr or not out.exists():
            raise RuntimeError("ngspice failed:\n" + p.stdout[-2000:] + p.stderr[-2000:])
        lines = out.read_text().split("\n")
    rows = [ln.split() for ln in lines[1:] if ln.strip()]
    n = int(round(tr["tstop"] / tr["tstep"]))
    if len(rows) != n + 1:
        raise RuntimeError(f"ngspice gave {len(rows)} rows, expected {n + 1}")
    csv = [",".join(["time"] + [f'"{n}"' if "," in n else n for n in names])]
    for k, r in enumerate(rows):
        csv.append(",".join([f"{k * tr['tstep']:.9e}"] + [f"{float(v):.9e}" for v in r[1:]]))
    return "\n".join(csv) + "\n"


if __name__ == "__main__":
    sys.stdout.write(run(Path(sys.argv[1]).read_text()))
