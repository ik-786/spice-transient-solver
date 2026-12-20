"""Compares a simulator's CSV output with the ngspice waveforms (used by test_outputs.py).

Every column must have the expected name and every row the expected time. A
value passes when it is within the tolerance of the expected waveform over the
sample before, the sample itself and the sample after (a tube one sample wide
in time), so a switching edge that lands a fraction of a step earlier or later
does not fail a correct simulator. The tolerance of a waveform is 1% of its
peak-to-peak range, or of a tenth of its largest magnitude if that is larger,
plus 1e-9.
"""

import csv
import io
import math

REL = 0.01


def _table(text):
    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if r and any(c.strip() for c in r)]
    head = [h.strip().lower().replace(" ", "") for h in rows[0]]
    body = [[float(c) for c in r] for r in rows[1:]]
    return head, body


def check(stdout: str, expected: str):
    """None if the output matches, otherwise what is wrong with it."""
    eh, eb = _table(expected)
    try:
        gh, gb = _table(stdout)
    except (ValueError, IndexError) as e:
        return f"output is not a CSV of numbers: {e}"
    if gh != eh:
        return f"columns {gh}, expected {eh}"
    if len(gb) != len(eb):
        return f"{len(gb)} rows, expected {len(eb)}"
    step = eb[1][0] - eb[0][0]
    for k, (g, e) in enumerate(zip(gb, eb)):
        if len(g) != len(e):
            return f"row {k} has {len(g)} values, expected {len(e)}"
        if not all(math.isfinite(v) for v in g):
            return f"row {k} has a non-finite value"
        if abs(g[0] - e[0]) > 1e-6 * step:
            return f"row {k} is at t={g[0]:g}, expected {e[0]:g}"
    for j in range(1, len(eh)):
        ref = [r[j] for r in eb]
        got = [r[j] for r in gb]
        span = max(ref) - min(ref)
        tol = REL * max(span, 0.1 * max(abs(v) for v in ref)) + 1e-9
        for k, v in enumerate(got):
            near = ref[max(0, k - 1):k + 2]
            dev = max(0.0, min(near) - v, v - max(near))
            if dev > tol:
                return (f"{eh[j]} at t={eb[k][0]:.6g}: {v:.6g}, expected {ref[k]:.6g} "
                        f"(off by {dev:.3g}, tolerance {tol:.3g})")
    return None


def worst(stdout: str, expected: str) -> float:
    """Largest deviation as a fraction of the tolerance (for calibration)."""
    eh, eb = _table(expected)
    gh, gb = _table(stdout)
    out = 0.0
    for j in range(1, len(eh)):
        ref = [r[j] for r in eb]
        got = [r[j] for r in gb]
        span = max(ref) - min(ref)
        tol = REL * max(span, 0.1 * max(abs(v) for v in ref)) + 1e-9
        for k, v in enumerate(got):
            near = ref[max(0, k - 1):k + 2]
            out = max(out, max(0.0, min(near) - v, v - max(near)) / tol)
    return out
