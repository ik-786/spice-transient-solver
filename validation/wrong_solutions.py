"""Plausible but wrong simulators, each one edit away from the reference solution.

Each is what a careful implementation produces when it misses one rule of SPICE
netlists, sources or device models. scripts/run_local.py builds every variant
from solution/tran.py and requires it to score 0.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Wrong:
    name: str
    fixed: str
    broken: str
    what: str


WRONG = [
    Wrong("m_suffix_is_mega",
          '"m": 1e-3,', '"m": 1e6,',
          "Reads the SPICE suffix M as mega. In SPICE M is milli; mega is MEG."),
    Wrong("meg_suffix_unknown",
          r"(meg|mil|t|g|k|m|u|n|p|f)?[a-z]*$", r"(mil|t|g|k|m|u|n|p|f)?[a-z]*$",
          "Does not know MEG, so 2MEG is read as 2 milli followed by ignored letters."),
    Wrong("pulse_zero_edges",
          """            tr = tr if tr > 0 else tstep
            tf = tf if tf > 0 else tstep""",
          """            tr = tr if tr > 0 else 1e-12
            tf = tf if tf > 0 else 1e-12""",
          "Treats an omitted or zero PULSE rise and fall time as an ideal step, not TSTEP."),
    Wrong("pulse_default_width_zero",
          "pw = pw if pw > 0 else tstop", "pw = pw",
          "Gives an omitted PULSE width zero instead of TSTOP."),
    Wrong("sin_phase_in_radians",
          "math.sin(2 * math.pi * f * (t - td) + math.radians(ph))",
          "math.sin(2 * math.pi * f * (t - td) + ph)",
          "Reads the SIN phase in radians; SPICE gives it in degrees."),
    Wrong("sin_before_delay_is_offset",
          "                return vo + va * math.sin(math.radians(ph))",
          "                return vo",
          "Holds a delayed SIN at its offset before TD, ignoring the phase."),
    Wrong("pwl_zero_before_first_point",
          """        if t <= pts[0][0]:
            return pts[0][1]""",
          """        if t <= pts[0][0]:
            return 0.0""",
          "Makes a PWL source zero before its first point instead of holding the first value."),
    Wrong("cccs_sign_flipped",
          """                if a >= 0:
                    A[a, cb] += e["value"]
                if b >= 0:
                    A[b, cb] -= e["value"]""",
          """                if a >= 0:
                    A[a, cb] -= e["value"]
                if b >= 0:
                    A[b, cb] += e["value"]""",
          "Reverses the direction of an F source's output current."),
    Wrong("ccvs_sign_flipped",
          '                    A[br, self.branch[e["ctrl"]]] -= e["value"]',
          '                    A[br, self.branch[e["ctrl"]]] += e["value"]',
          "Reverses the polarity of an H source."),
    Wrong("current_source_reversed",
          '                self.stamp_i(rhs, *e["nodes"], e["w"](t) * srcfac)',
          '                self.stamp_i(rhs, *e["nodes"], -e["w"](t) * srcfac)',
          "Lets an independent current source push current into n+ instead of drawing it from n+."),
    Wrong("source_current_sign",
          "                vals.append(x[self.branch[args[0]]])",
          "                vals.append(-x[self.branch[args[0]]])",
          "Reports i(V) as the current delivered by the source rather than the current into its + terminal."),
    Wrong("no_mutual_inductance",
          '                self.mutual.append((e["l1"], e["l2"], e["value"] * math.sqrt(l1["value"] * l2["value"])))',
          "                pass",
          "Ignores K lines."),
    Wrong("uic_ignored",
          '''        if tr["uic"]:
            # the t = 0 solution''',
          '''        if False:
            # the t = 0 solution''',
          "Always starts from the DC operating point, ignoring UIC and the element initial conditions."),
    Wrong("no_transit_time",
          "    q, c = tt * cd[0], tt * cd[1]", "    q, c = 0.0, 0.0",
          "Leaves out the diode diffusion charge TT*Id, so there is no reverse recovery."),
    Wrong("no_diode_series_resistance",
          '                if p["rs"] > 0:', '                if False:',
          "Ignores the diode series resistance RS."),
    Wrong("no_body_effect",
          '    von = p["vto_n"] + gamma * (sarg - math.sqrt(phi))', '    von = p["vto_n"]',
          "Uses VTO as the threshold whatever the source-bulk voltage."),
    Wrong("no_source_drain_swap",
          """            ids, gm, gds, gmbs = mos_ids(vgd, -vds, vbd, p, e["beta"])""",
          """            ids, gm, gds, gmbs = 0.0, 0.0, 0.0, 0.0""",
          "Lets a MOSFET conduct only with its drain above its source, as if it were not symmetric."),
    Wrong("lambda_in_saturation_only",
          """        ids = betap * vds * (vgst - 0.5 * vds)
        gm = betap * vds
        gds = betap * (vgst - vds) + lam * beta * vds * (vgst - 0.5 * vds)""",
          """        ids = beta * vds * (vgst - 0.5 * vds)
        gm = beta * vds
        gds = beta * (vgst - vds)""",
          "Applies channel-length modulation only in saturation; level 1 applies (1 + LAMBDA*VDS) in both regions."),
    Wrong("subcircuit_nodes_global",
          "        return prefix + n\n", "        return n\n",
          "Does not make a subcircuit's internal nodes local to the instance."),
    Wrong("continuation_lines_dropped",
          """        if s.startswith("+"):
            if out:
                out[-1] += " " + s[1:].strip()
            continue""",
          """        if s.startswith("+"):
            continue""",
          "Drops '+' continuation lines."),
    Wrong("title_line_parsed",
          """        if i == 0:
            continue  # title line""",
          """        if i == 0 and not ln[:1].lower() in "rclvi":
            continue  # title line""",
          "Reads the first line as an element when it looks like one; in SPICE it is always the title."),
]


def apply(source: str, wrongs) -> str:
    for w in wrongs:
        n = source.count(w.fixed)
        if n != 1:
            raise ValueError(f"{w.name}: expected exactly one match, found {n}")
        source = source.replace(w.fixed, w.broken)
    return source
