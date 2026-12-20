"""Reference transient circuit simulator for a SPICE netlist.

    python tran.py NETLIST > waveforms.csv

Reads the netlist subset described in /app/docs/SPEC.md, finds the DC operating
point (or starts from the element initial conditions with UIC), integrates the
circuit with the trapezoidal rule and prints the .print quantities at every
multiple of TSTEP from 0 to TSTOP as CSV.

Python 3.11 standard library and numpy only. The method is modified nodal
analysis with Newton-Raphson on companion models, SPICE junction voltage
limiting, gmin and source stepping for hard operating points, a fixed internal
step refined around every source breakpoint, and backward Euler for the first
step after each breakpoint.
"""

from __future__ import annotations

import ast
import math
import operator
import re
import sys

import numpy as np

KOQ = 1.38064852e-23 / 1.6021766208e-19  # Boltzmann constant over electron charge
TEMP = 300.15  # 27 C
VT = KOQ * TEMP
GMIN = 1e-12
SUFFIX = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "mil": 25.4e-6, "m": 1e-3, "u": 1e-6, "n": 1e-9,
          "p": 1e-12, "f": 1e-15}
NUM = re.compile(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(meg|mil|t|g|k|m|u|n|p|f)?[a-z]*$")


# ------------------------------------------------------------------ parsing

def number(tok: str, params: dict) -> float:
    tok = tok.strip().lower()
    if tok.startswith("{") and tok.endswith("}"):
        return expression(tok[1:-1], params)
    if tok in params:
        return params[tok]
    m = NUM.match(tok)
    if not m:
        raise ValueError(f"not a number: {tok!r}")
    return float(m.group(1)) * SUFFIX.get(m.group(2) or "", 1.0)


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"sqrt": math.sqrt, "exp": math.exp, "log": math.log, "abs": abs, "sin": math.sin, "cos": math.cos,
          "pi": math.pi}


def expression(text: str, params: dict) -> float:
    # numbers with suffixes become plain floats before Python parses the expression
    def repl(m):
        return repr(number(m.group(0), {}))
    text = re.sub(r"(?<![a-z_])(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?(?:meg|mil|[tgkmunpf])?[a-z]*", repl, text.lower())
    tree = ast.parse(text, mode="eval")

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant):
            return float(n.value)
        if isinstance(n, ast.BinOp):
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp):
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Name):
            if n.id in params:
                return params[n.id]
            if n.id == "pi":
                return math.pi
            raise ValueError(f"unknown parameter {n.id}")
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            return _FUNCS[n.func.id](*[ev(a) for a in n.args])
        raise ValueError(f"bad expression {text!r}")
    return ev(tree)


def logical_lines(text: str):
    """Lines with comments removed and '+' continuations joined. The first line is the title."""
    raw = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out = []
    for i, ln in enumerate(raw):
        if i == 0:
            continue  # title line
        s = ln.strip()
        if not s or s.startswith("*"):
            continue
        for mark in (";", "$ "):
            j = s.find(mark)
            if j >= 0:
                s = s[:j].strip()
        if not s:
            continue
        if s.startswith("+"):
            if out:
                out[-1] += " " + s[1:].strip()
            continue
        out.append(s)
    return out


def tokens(line: str) -> list[str]:
    """Split a line, keeping {expressions} whole; '(' ')' ',' separate; 'a = b' becomes 'a=b'."""
    line = line.lower()
    out, buf, depth = [], "", 0
    for ch in line:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        if depth == 0 and ch in " \t(),":
            if buf:
                out.append(buf)
                buf = ""
            continue
        buf += ch
    if buf:
        out.append(buf)
    merged = []
    i = 0
    while i < len(out):
        t = out[i]
        if t == "=" and merged and i + 1 < len(out):
            merged[-1] = merged[-1] + "=" + out[i + 1]
            i += 2
            continue
        if t.endswith("=") and i + 1 < len(out):
            merged.append(t + out[i + 1])
            i += 2
            continue
        if t.startswith("=") and merged:
            merged[-1] += t
            i += 1
            continue
        merged.append(t)
        i += 1
    return merged


def keyvals(toks, params):
    kv, rest = {}, []
    for t in toks:
        if "=" in t:
            k, v = t.split("=", 1)
            kv[k] = v
        else:
            rest.append(t)
    return kv, rest


class Netlist:
    def __init__(self, text: str):
        self.params: dict = {}
        self.models: dict = {}
        self.subckts: dict = {}
        self.elements: list = []
        self.tran = None
        self.prints: list = []
        lines = logical_lines(text)
        top, i = [], 0
        while i < len(lines):
            tk = tokens(lines[i])
            if tk[0] == ".subckt":
                name, ports = tk[1], [p for p in tk[2:] if "=" not in p]
                body = []
                i += 1
                depth = 0
                while True:
                    t2 = tokens(lines[i])
                    if t2[0] == ".subckt":
                        depth += 1
                    if t2[0] == ".ends":
                        if depth == 0:
                            break
                        depth -= 1
                    body.append(lines[i])
                    i += 1
                self.subckts[name] = (ports, body)
            else:
                top.append(lines[i])
            i += 1
        for ln in top:
            tk = tokens(ln)
            if tk[0] == ".param":
                for t in tk[1:]:
                    k, v = t.split("=", 1)
                    self.params[k] = number(v, self.params)
        for ln in top:
            tk = tokens(ln)
            if tk[0] == ".model":
                self._model(tk)
        for ln in self._all_models_in_subckts():
            self._model(tokens(ln))
        for ln in top:
            tk = tokens(ln)
            if tk[0].startswith("."):
                self._control(tk)
            else:
                self._element(tk, "", {})

    def _all_models_in_subckts(self):
        for ports, body in self.subckts.values():
            for ln in body:
                if tokens(ln)[0] == ".model":
                    yield ln

    def _model(self, tk):
        name, kind = tk[1], tk[2]
        kv, _ = keyvals(tk[3:], self.params)
        self.models[name] = (kind, {k: number(v, self.params) for k, v in kv.items()})

    def _control(self, tk):
        if tk[0] == ".tran":
            args = [t for t in tk[1:] if t != "uic"]
            vals = [number(a, self.params) for a in args]
            tstep, tstop = vals[0], vals[1]
            tmax = vals[3] if len(vals) > 3 else None
            self.tran = {"tstep": tstep, "tstop": tstop, "tmax": tmax, "uic": "uic" in tk[1:]}
        elif tk[0] == ".print":
            items = tk[2:] if tk[1] == "tran" else tk[1:]
            i = 0
            while i < len(items):
                it = items[i]
                if it in ("v", "i"):
                    # tokens() split v(a,b) into v a b: rebuild
                    j = i + 1
                    args = []
                    while j < len(items) and items[j] not in ("v", "i"):
                        args.append(items[j])
                        j += 1
                    self.prints.append((it, args))
                    i = j
                else:
                    i += 1

    def _node(self, n, prefix, portmap):
        if n in ("0", "gnd"):
            return "0"
        if n in portmap:
            return portmap[n]
        return prefix + n

    def _element(self, tk, prefix, portmap):
        name = prefix + tk[0]
        kind = tk[0][0]
        P = self.params
        nd = lambda n: self._node(n, prefix, portmap)  # noqa: E731
        if kind == "x":
            sub = tk[-1]
            ports, body = self.subckts[sub]
            nodes = [nd(n) for n in tk[1:1 + len(ports)]]
            pm = dict(zip(ports, nodes))
            for ln in body:
                t2 = tokens(ln)
                if t2[0].startswith("."):
                    continue
                self._element(t2, name + ".", pm)
            return
        if kind in "rcl":
            kv, rest = keyvals(tk[3:], P)
            self.elements.append({"kind": kind, "name": name, "nodes": [nd(tk[1]), nd(tk[2])],
                                  "value": number(rest[0], P), "ic": number(kv["ic"], P) if "ic" in kv else None})
        elif kind == "k":
            self.elements.append({"kind": "k", "name": name, "l1": prefix + tk[1], "l2": prefix + tk[2],
                                  "value": number(tk[3], P)})
        elif kind in "vi":
            self.elements.append({"kind": kind, "name": name, "nodes": [nd(tk[1]), nd(tk[2])],
                                  "wave": self._wave(tk[3:])})
        elif kind in "eg":
            self.elements.append({"kind": kind, "name": name, "nodes": [nd(t) for t in tk[1:5]],
                                  "value": number(tk[5], P)})
        elif kind in "fh":
            self.elements.append({"kind": kind, "name": name, "nodes": [nd(tk[1]), nd(tk[2])],
                                  "ctrl": prefix + tk[3], "value": number(tk[4], P)})
        elif kind == "d":
            self.elements.append({"kind": "d", "name": name, "nodes": [nd(tk[1]), nd(tk[2])], "model": tk[3]})
        elif kind == "m":
            kv, rest = keyvals(tk[6:], P)
            self.elements.append({"kind": "m", "name": name, "nodes": [nd(t) for t in tk[1:5]], "model": tk[5],
                                  "w": number(kv.get("w", "100u"), P), "l": number(kv.get("l", "100u"), P)})
        else:
            raise ValueError(f"unsupported element {tk[0]}")

    def _wave(self, tk):
        P = self.params
        tk = [t for t in tk if t not in ("ac",)]
        out = {"dc": 0.0, "fn": None, "args": []}
        i = 0
        while i < len(tk):
            t = tk[i]
            if t == "dc":
                out["dc"] = number(tk[i + 1], P)
                i += 2
            elif t in ("pulse", "sin", "pwl", "exp"):
                args = []
                j = i + 1
                while j < len(tk) and tk[j] not in ("pulse", "sin", "pwl", "exp", "dc"):
                    args.append(number(tk[j], P))
                    j += 1
                out["fn"], out["args"] = t, args
                i = j
            else:
                out["dc"] = number(t, P)
                i += 1
        return out


# --------------------------------------------------------------- waveforms

class Wave:
    def __init__(self, w, tstep, tstop):
        self.dc, self.fn, a = w["dc"], w["fn"], list(w["args"])
        self.tstep, self.tstop = tstep, tstop
        if self.fn == "pulse":
            a += [0.0] * (7 - len(a))
            v1, v2, td, tr, tf, pw, per = a[:7]
            tr = tr if tr > 0 else tstep
            tf = tf if tf > 0 else tstep
            pw = pw if pw > 0 else tstop
            per = per if per > 0 else tstop
            self.a = (v1, v2, td, tr, tf, pw, per)
        elif self.fn == "sin":
            a += [0.0] * (6 - len(a))
            vo, va, freq, td, theta, phase = a[:6]
            freq = freq if freq > 0 else 1.0 / tstop
            self.a = (vo, va, freq, td, theta, phase)
        elif self.fn == "exp":
            a += [0.0] * (6 - len(a))
            v1, v2, td1, tau1, td2, tau2 = a[:6]
            td1 = td1 if td1 > 0 else 0.0
            tau1 = tau1 if tau1 > 0 else tstep
            td2 = td2 if td2 > 0 else td1 + tstep
            tau2 = tau2 if tau2 > 0 else tstep
            self.a = (v1, v2, td1, tau1, td2, tau2)
        elif self.fn == "pwl":
            self.a = list(zip(a[0::2], a[1::2]))

    def __call__(self, t):
        if self.fn is None:
            return self.dc
        if self.fn == "pulse":
            v1, v2, td, tr, tf, pw, per = self.a
            if t < td:
                return v1
            tt = (t - td) % per if per > 0 else t - td
            if tt < tr:
                return v1 + (v2 - v1) * tt / tr
            if tt < tr + pw:
                return v2
            if tt < tr + pw + tf:
                return v2 + (v1 - v2) * (tt - tr - pw) / tf
            return v1
        if self.fn == "sin":
            vo, va, f, td, th, ph = self.a
            if t <= td:
                return vo + va * math.sin(math.radians(ph))
            return vo + va * math.exp(-(t - td) * th) * math.sin(2 * math.pi * f * (t - td) + math.radians(ph))
        if self.fn == "exp":
            v1, v2, td1, tau1, td2, tau2 = self.a
            if t <= td1:
                return v1
            v = v1 + (v2 - v1) * (1 - math.exp(-(t - td1) / tau1))
            if t > td2:
                v += (v1 - v2) * (1 - math.exp(-(t - td2) / tau2))
            return v
        pts = self.a
        if t <= pts[0][0]:
            return pts[0][1]
        for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
            if t <= t1:
                return v0 + (v1 - v0) * (t - t0) / (t1 - t0) if t1 > t0 else v1
        return pts[-1][1]

    def breakpoints(self, tstop):
        out = []
        if self.fn == "pulse":
            v1, v2, td, tr, tf, pw, per = self.a
            k = 0
            while True:
                base = td + k * per
                if base > tstop:
                    break
                out += [base, base + tr, base + tr + pw, base + tr + pw + tf]
                k += 1
                if per <= 0:
                    break
        elif self.fn == "pwl":
            out = [p[0] for p in self.a]
        elif self.fn == "sin":
            out = [self.a[3]]
        elif self.fn == "exp":
            out = [self.a[2], self.a[4]]
        return [b for b in out if 0 < b < tstop]


# ------------------------------------------------------------------ devices

def pnjlim(vnew, vold, vt, vcrit):
    """SPICE junction voltage limiting."""
    if vnew > vcrit and abs(vnew - vold) > 2 * vt:
        if vold > 0:
            arg = 1 + (vnew - vold) / vt
            vnew = vold + vt * math.log(arg) if arg > 0 else vcrit
        else:
            vnew = vt * math.log(vnew / vt)
    return vnew


def diode_iv(vd, isat, nvt):
    if vd >= -3 * nvt:
        e = math.exp(min(vd / nvt, 700.0))
        return isat * (e - 1) + GMIN * vd, isat * e / nvt + GMIN
    arg = 3 * nvt / (vd * math.e)
    arg = arg ** 3
    return -isat * (1 + arg) + GMIN * vd, isat * 3 * arg / vd + GMIN


def diode_charge(vd, cd, p):
    """Junction charge and capacitance: diffusion TT*Id plus depletion with FC linearisation."""
    tt, cjo, vj, m, fc = p["tt"], p["cjo"], p["vj"], p["m"], p["fc"]
    q, c = tt * cd[0], tt * cd[1]
    if cjo > 0:
        if vd < fc * vj:
            arg = 1 - vd / vj
            sarg = arg ** (-m)
            q += vj * cjo * (1 - arg * sarg) / (1 - m)
            c += cjo * sarg
        else:
            f1 = vj * (1 - (1 - fc) ** (1 - m)) / (1 - m)
            f2 = (1 - fc) ** (1 + m)
            f3 = 1 - fc * (1 + m)
            czof2 = cjo / f2
            q += cjo * f1 + czof2 * (f3 * (vd - fc * vj) + (m / (2 * vj)) * (vd * vd - (fc * vj) ** 2))
            c += czof2 * (f3 + m * vd / vj)
    return q, c


def mos_ids(vgs, vds, vbs, p, beta):
    """Level 1 drain current and its derivatives, for normal mode (vds >= 0), type-normalised voltages."""
    phi, gamma, lam = p["phi"], p["gamma"], p["lambda"]
    if vbs <= 0:
        sarg = math.sqrt(phi - vbs)
    else:
        sphi = math.sqrt(phi)
        sarg = max(0.0, sphi / (1 + 0.5 * vbs / phi))
    von = p["vto_n"] + gamma * (sarg - math.sqrt(phi))
    vgst = vgs - von
    if vgst <= 0:
        return 0.0, 0.0, 0.0, 0.0
    arg = gamma / (2 * sarg) if sarg > 0 else 0.0
    betap = beta * (1 + lam * vds)
    if vgst <= vds:  # saturation
        ids = betap * vgst * vgst * 0.5
        gm = betap * vgst
        gds = lam * beta * vgst * vgst * 0.5
    else:
        ids = betap * vds * (vgst - 0.5 * vds)
        gm = betap * vds
        gds = betap * (vgst - vds) + lam * beta * vds * (vgst - 0.5 * vds)
    gmbs = gm * arg
    return ids, gm, gds, gmbs


# ----------------------------------------------------------------- circuit

class Circuit:
    def __init__(self, net: Netlist):
        self.net = net
        tr = net.tran
        self.tstep, self.tstop = tr["tstep"], tr["tstop"]
        self.nodes = {"0": -1}
        self.elems = []

        def node(n):
            if n not in self.nodes:
                self.nodes[n] = len(self.nodes) - 1
            return self.nodes[n]

        for e in net.elements:
            if e["kind"] == "k":
                continue
            for n in e["nodes"]:
                node(n)
        # diode series resistance gets an internal node
        for e in net.elements:
            e = dict(e)
            if e["kind"] == "d":
                kind, mp = net.models[e["model"]]
                p = {"is": 1e-14, "n": 1.0, "rs": 0.0, "tt": 0.0, "cjo": 0.0, "vj": 1.0, "m": 0.5, "fc": 0.5}
                p.update({k: v for k, v in mp.items() if k in p})
                p["cjo"] = mp.get("cj0", p["cjo"])
                if "cjo" in mp:
                    p["cjo"] = mp["cjo"]
                e["p"] = p
                a, k = e["nodes"]
                if p["rs"] > 0:
                    inner = e["name"] + "#a"
                    self.nodes[inner] = len(self.nodes) - 1
                    e["inner"] = inner
                e["nvt"] = p["n"] * VT
                e["vcrit"] = e["nvt"] * math.log(e["nvt"] / (math.sqrt(2) * p["is"]))
            elif e["kind"] == "m":
                kind, mp = net.models[e["model"]]
                p = {"vto": 0.0, "kp": 2e-5, "gamma": 0.0, "phi": 0.6, "lambda": 0.0, "ld": 0.0, "is": 1e-14}
                p.update({k: v for k, v in mp.items() if k in p})
                e["type"] = 1 if kind == "nmos" else -1
                p["vto_n"] = p["vto"] * e["type"]
                e["p"] = p
                e["beta"] = p["kp"] * e["w"] / (e["l"] - 2 * p["ld"])
            elif e["kind"] in "vi":
                e["w"] = Wave(e["wave"], self.tstep, self.tstop)
            self.elems.append(e)
        # renumber branches after internal nodes
        self.nn = len(self.nodes) - 1
        self.branch = {}
        nb = 0
        for e in self.elems:
            if e["kind"] in ("v", "l", "e", "h"):
                self.branch[e["name"]] = self.nn + nb
                nb += 1
        self.size = self.nn + nb
        self.mutual = []
        for e in net.elements:
            if e["kind"] == "k":
                l1 = next(x for x in self.elems if x["name"] == e["l1"])
                l2 = next(x for x in self.elems if x["name"] == e["l2"])
                self.mutual.append((e["l1"], e["l2"], e["value"] * math.sqrt(l1["value"] * l2["value"])))
        self.inds = [e for e in self.elems if e["kind"] == "l"]
        self.caps = [e for e in self.elems if e["kind"] == "c"]
        self.diodes = [e for e in self.elems if e["kind"] == "d"]
        self.mosfets = [e for e in self.elems if e["kind"] == "m"]
        self.idx = lambda n: self.nodes[n]  # noqa: E731

    # node voltage helper
    def v(self, x, n):
        i = self.nodes[n]
        return 0.0 if i < 0 else x[i]

    def stamp_g(self, A, a, b, g):
        ia, ib = self.nodes[a], self.nodes[b]
        if ia >= 0:
            A[ia, ia] += g
        if ib >= 0:
            A[ib, ib] += g
        if ia >= 0 and ib >= 0:
            A[ia, ib] -= g
            A[ib, ia] -= g

    def stamp_i(self, rhs, a, b, i):
        """Current i flowing from node a through the element to node b."""
        ia, ib = self.nodes[a], self.nodes[b]
        if ia >= 0:
            rhs[ia] -= i
        if ib >= 0:
            rhs[ib] += i

    def load(self, x, t, mode, coef, state, srcfac=1.0, gmin_extra=0.0):
        """Builds the linearised system at iterate x. mode: 'dc', 'uic0' or 'tran'; in a transient
        step the derivative of a charge or flux y is c0*y + c1*y_prev + c2*y_prev2 (coef)."""
        n = self.size
        A = np.zeros((n, n))
        rhs = np.zeros(n)
        for e in self.elems:
            k = e["kind"]
            if k == "r":
                self.stamp_g(A, *e["nodes"], 1.0 / e["value"])
            elif k == "c":
                a, b = e["nodes"]
                if mode == "dc":
                    continue
                if mode == "uic0":
                    # t = 0 with UIC: the capacitor holds its IC (0 if none)
                    G = 1e12
                    self.stamp_g(A, a, b, G)
                    self.stamp_i(rhs, a, b, -G * (e["ic"] or 0.0))
                    continue
                c0, c1, c2 = coef
                v1, v2 = state["c"][e["name"]]
                C = e["value"]
                self.stamp_g(A, a, b, C * c0)
                self.stamp_i(rhs, a, b, C * (c1 * v1 + c2 * v2))
            elif k in ("v", "e", "h", "l"):
                br = self.branch[e["name"]]
                a, b = e["nodes"][0], e["nodes"][1]
                ia, ib = self.nodes[a], self.nodes[b]
                if ia >= 0:
                    A[ia, br] += 1
                if ib >= 0:
                    A[ib, br] -= 1
                if k == "l" and mode == "uic0":
                    # t = 0 with UIC: the inductor carries its IC (0 if none)
                    A[br, br] = 1.0
                    rhs[br] = e["ic"] or 0.0
                    continue
                if ia >= 0:
                    A[br, ia] += 1
                if ib >= 0:
                    A[br, ib] -= 1
                if k == "v":
                    rhs[br] = e["w"](t) * srcfac
                elif k == "e":
                    c1, c2 = self.nodes[e["nodes"][2]], self.nodes[e["nodes"][3]]
                    if c1 >= 0:
                        A[br, c1] -= e["value"]
                    if c2 >= 0:
                        A[br, c2] += e["value"]
                elif k == "h":
                    A[br, self.branch[e["ctrl"]]] -= e["value"]
                elif k == "l":
                    if mode == "dc":
                        continue  # short circuit: v = 0
                    # v = d(flux)/dt, flux = L i + sum of M i_other, discretised
                    c0, c1, c2 = coef
                    f1, f2 = state["l"][e["name"]]
                    A[br, br] -= c0 * e["value"]
                    rhs[br] = c1 * f1 + c2 * f2
            elif k == "i":
                self.stamp_i(rhs, *e["nodes"], e["w"](t) * srcfac)
            elif k == "g":
                a, b, c1, c2 = [self.nodes[nn] for nn in e["nodes"]]
                g = e["value"]
                for r, s in ((a, 1), (b, -1)):
                    if r < 0:
                        continue
                    if c1 >= 0:
                        A[r, c1] += s * g
                    if c2 >= 0:
                        A[r, c2] -= s * g
            elif k == "f":
                a, b = self.nodes[e["nodes"][0]], self.nodes[e["nodes"][1]]
                cb = self.branch[e["ctrl"]]
                if a >= 0:
                    A[a, cb] += e["value"]
                if b >= 0:
                    A[b, cb] -= e["value"]
        if mode not in ("dc", "uic0"):
            for l1, l2, M in self.mutual:
                b1, b2 = self.branch[l1], self.branch[l2]
                A[b1, b2] -= coef[0] * M
                A[b2, b1] -= coef[0] * M
        for e in self.diodes:
            self._load_diode(e, x, A, rhs, mode, coef, state)
        for e in self.mosfets:
            self._load_mos(e, x, A, rhs)
        if gmin_extra or mode == "uic0":
            # with UIC a node can be left with only current sources at t = 0: gmin keeps it solvable
            for i in range(self.nn):
                A[i, i] += gmin_extra or GMIN
        return A, rhs

    def _load_diode(self, e, x, A, rhs, mode, coef, state):
        p = e["p"]
        a, k = e["nodes"]
        anode = e.get("inner", a)
        if "inner" in e:
            self.stamp_g(A, a, anode, 1.0 / p["rs"])
        vd = e["vd"]
        cd, gd = diode_iv(vd, p["is"], e["nvt"])
        if mode not in ("dc", "uic0") and (p["tt"] > 0 or p["cjo"] > 0):
            q, c = diode_charge(vd, (cd, gd), p)
            q1, q2 = state["d"][e["name"]]
            c0, c1, c2 = coef
            cd += c0 * q + c1 * q1 + c2 * q2
            gd += c0 * c
        self.stamp_g(A, anode, k, gd)
        self.stamp_i(rhs, anode, k, cd - gd * vd)

    def _load_mos(self, e, x, A, rhs):
        d, g, s, b = e["nodes"]
        ty = e["type"]
        vgs, vds, vbs = e["vgs"], e["vds"], e["vbs"]  # type-normalised, limited
        p = e["p"]
        if vds >= 0:
            ids, gm, gds, gmbs = mos_ids(vgs, vds, vbs, p, e["beta"])
            dn, sn = d, s
            vgsx, vdsx, vbsx = vgs, vds, vbs
        else:
            vgd, vbd = vgs - vds, vbs - vds
            ids, gm, gds, gmbs = mos_ids(vgd, -vds, vbd, p, e["beta"])
            dn, sn = s, d
            vgsx, vdsx, vbsx = vgd, -vds, vbd
        # current ty*ids flows from dn to sn; linearise in the swapped frame
        ieq = ty * (ids - gm * vgsx - gds * vdsx - gmbs * vbsx)
        D, G, S, B = (self.nodes[nn] for nn in (dn, g, sn, b))
        for row, sign in ((D, 1), (S, -1)):
            if row < 0:
                continue
            for col, val in ((G, gm), (D, gds), (B, gmbs), (S, -(gm + gds + gmbs))):
                if col >= 0:
                    A[row, col] += sign * val
            rhs[row] -= sign * ieq
        # bulk junctions (bulk-drain, bulk-source), reverse biased in normal use
        for jn, vj in ((d, vbs - vds), (s, vbs)):
            isat = p["is"]
            if vj <= 0:
                gj = isat / VT + GMIN
                cj = isat / VT * vj + GMIN * vj
            else:
                ev = math.exp(min(vj / VT, 700.0))
                gj = isat * ev / VT + GMIN
                cj = isat * (ev - 1) + GMIN * vj
            # junction current ty*cj flows from bulk to jn
            self.stamp_g(A, b, jn, gj)
            self.stamp_i(rhs, b, jn, ty * (cj - gj * vj))

    # ------------------------------------------------------------- Newton
    def junctions(self, x, first=False):
        """Junction voltages from the iterate, with SPICE limiting against the previous values."""
        for e in self.diodes:
            a = e.get("inner", e["nodes"][0])
            vnew = self.v(x, a) - self.v(x, e["nodes"][1])
            if first or "vd" not in e:
                e["vd"] = vnew if not first else e.get("vd", 0.0)
                if first and "vd" not in e:
                    e["vd"] = 0.0
                continue
            e["vd"] = pnjlim(vnew, e["vd"], e["nvt"], e["vcrit"])
        for e in self.mosfets:
            d, g, s, b = e["nodes"]
            ty = e["type"]
            vgs = ty * (self.v(x, g) - self.v(x, s))
            vds = ty * (self.v(x, d) - self.v(x, s))
            vbs = ty * (self.v(x, b) - self.v(x, s))
            if "vgs" in e and not first:
                vgs = e["vgs"] + max(-0.5, min(0.5, vgs - e["vgs"]))
                vds = e["vds"] + max(-1.0, min(1.0, vds - e["vds"]))
            e["vgs"], e["vds"], e["vbs"] = vgs, vds, min(vbs, 0.5)

    def newton(self, x0, t, mode, coef, state, srcfac=1.0, gmin_extra=0.0, maxit=200):
        x = x0.copy()
        self.junctions(x, first=True)
        for it in range(maxit):
            A, rhs = self.load(x, t, mode, coef, state, srcfac, gmin_extra)
            try:
                xn = np.linalg.solve(A, rhs)
            except np.linalg.LinAlgError:
                return None
            dv = np.abs(xn - x)
            tol = 1e-6 * np.maximum(np.abs(xn), np.abs(x)) + np.concatenate(
                [np.full(self.nn, 1e-9), np.full(self.size - self.nn, 1e-12)])
            x = xn
            old = self._jstate()
            self.junctions(x)
            if it > 0 and np.all(dv <= tol) and self._jconverged(old):
                return x
        return None

    def _jstate(self):
        return [e.get("vd") for e in self.diodes] + [(e.get("vgs"), e.get("vds")) for e in self.mosfets]

    def _jconverged(self, old):
        new = self._jstate()
        for a, b in zip(old, new):
            if isinstance(a, tuple):
                if abs(a[0] - b[0]) > 1e-6 * max(1.0, abs(b[0])) or abs(a[1] - b[1]) > 1e-6 * max(1.0, abs(b[1])):
                    return False
            elif abs(a - b) > 1e-6 * max(1.0, abs(b)):
                return False
        return True

    def op(self):
        x0 = np.zeros(self.size)
        x = self.newton(x0, 0.0, "dc", None, None)
        if x is not None:
            return x
        # gmin stepping
        x = x0
        for gm in [1e-2, 1e-3, 1e-4, 1e-5, 1e-6, 1e-7, 1e-8, 1e-9, 1e-10, 0.0]:
            xr = self.newton(x, 0.0, "dc", None, None, gmin_extra=gm)
            if xr is None:
                break
            x = xr
        else:
            return x
        # source stepping
        x = x0
        for f in np.linspace(0.05, 1.0, 20):
            x = self.newton(x, 0.0, "dc", None, None, srcfac=float(f))
            if x is None:
                raise RuntimeError("no DC operating point")
        return x

    # ---------------------------------------------------------- transient
    def run(self):
        tr = self.net.tran
        if tr["uic"]:
            # the t = 0 solution with every capacitor at its IC and every inductor at its IC
            x = self.newton(np.zeros(self.size), 0.0, "uic0", None, None)
            if x is None:
                raise RuntimeError("no initial solution with UIC")
        else:
            x = self.op()
        # history of the integrated quantities: capacitor voltage, inductor flux, diode charge,
        # each as (previous step, step before)
        state = {"c": {}, "l": {}, "d": {}}
        for e in self.diodes:
            a = e.get("inner", e["nodes"][0])
            e["vd"] = self.v(x, a) - self.v(x, e["nodes"][1])
        self._update_state(x, state, first=True)
        if tr["uic"]:
            for e in self.caps:
                if e["ic"] is not None:
                    state["c"][e["name"]] = (e["ic"], e["ic"])
        nout = int(round(self.tstop / self.tstep))
        out_t = [k * self.tstep for k in range(nout + 1)]
        hmax = self.tstep / 40
        if tr["tmax"]:
            hmax = min(hmax, tr["tmax"])
        # source edges: at least 40 steps across every short rise, fall and PWL segment
        edges = []
        for e in self.elems:
            if e["kind"] in "vi":
                b = [0.0] + e["w"].breakpoints(self.tstop) + [self.tstop]
                for t0, t1 in zip(b, b[1:]):
                    if t1 - t0 > 0 and e["w"](t0 + 0.5 * (t1 - t0)) != e["w"](t0) and t1 - t0 < self.tstep * 2:
                        edges.append((t0, t1, (t1 - t0) / 40))
        bps = sorted(set(b for e in self.elems if e["kind"] in "vi" for b in e["w"].breakpoints(self.tstop)))
        eps = 1e-9 * self.tstep
        # every output instant and every source breakpoint is stepped onto exactly
        targets = []
        for tt in sorted(out_t[1:] + bps):
            # an output instant and a breakpoint a rounding error apart are one target
            if targets and tt - targets[-1] <= 1e-9 * self.tstep:
                continue
            targets.append(tt)
        bps = [b for b in bps if any(abs(b - tt) <= 1e-9 * self.tstep for tt in targets)]
        rows = [self._sample(x, 0.0)]
        t, j, k = 0.0, 0, 1
        after_break = True
        h_prev = None
        bset = set(bps)
        h_next = hmax / 20
        x_prev2 = None
        vscale = max(1.0, float(np.abs(x[:self.nn]).max()) if self.nn else 1.0)
        while j < len(targets):
            goal = targets[j]
            h = min(hmax, h_next, goal - t)
            for t0, t1, hl in edges:
                if t0 - eps <= t < t1 - eps:
                    h = min(h, hl)
            if after_break:
                h = min(h, hmax / 20)
            if goal - (t + h) < 1e-3 * h:
                h = goal - t
            order1 = after_break or h_prev is None
            while True:
                saved = [dict(vd=e.get("vd")) for e in self.diodes] + [
                    dict(vgs=e.get("vgs"), vds=e.get("vds"), vbs=e.get("vbs")) for e in self.mosfets]
                xn = self.newton(x, t + h, "tran", self._coef(h, None if order1 else h_prev), state)
                ok = xn is not None
                if ok and not order1 and x_prev2 is not None and h > 1e-3 * hmax:
                    # local error check: the step may not leave the linear extrapolation of the last
                    # two points by more than 0.2% of the circuit's voltage scale
                    pred = x + (x - x_prev2) * (h / h_prev)
                    err = float(np.abs(xn[:self.nn] - pred[:self.nn]).max()) if self.nn else 0.0
                    ok = err <= 2e-3 * vscale
                if ok:
                    break
                for e, sv in zip(self.diodes + self.mosfets, saved):
                    e.update(sv)
                h /= 4
                if xn is None:
                    order1 = True
                if h < 1e-21:
                    raise RuntimeError(f"timestep too small at t={t}")
            self._update_state(xn, state)
            vscale = max(vscale, float(np.abs(xn[:self.nn]).max()) if self.nn else 1.0)
            h_next = h * 2
            h_prev = h
            x_prev2 = x
            x, t = xn, t + h
            after_break = False
            if abs(t - goal) <= eps:
                t = goal
                after_break = any(abs(goal - b) <= eps for b in bset)
                if after_break:
                    x_prev2 = None
                j += 1
                while k < len(out_t) and abs(out_t[k] - t) <= eps:
                    rows.append(self._sample(x, t))
                    k += 1
        return out_t, rows

    @staticmethod
    def _coef(h, h_prev):
        """Derivative weights: backward Euler, or variable-step BDF2 (Gear) when a previous step exists."""
        if h_prev is None:
            return (1.0 / h, -1.0 / h, 0.0)
        w = h / h_prev
        return ((1 + 2 * w) / ((1 + w) * h), -(1 + w) / h, w * w / ((1 + w) * h))

    def _update_state(self, x, state, first=False):
        def push(store, name, y):
            prev = store.get(name, (y, y))
            store[name] = (y, y if first else prev[0])
        for e in self.caps:
            push(state["c"], e["name"], self.v(x, e["nodes"][0]) - self.v(x, e["nodes"][1]))
        cur = {e["name"]: x[self.branch[e["name"]]] for e in self.inds}
        flux = {e["name"]: e["value"] * cur[e["name"]] for e in self.inds}
        for l1, l2, M in self.mutual:
            flux[l1] += M * cur[l2]
            flux[l2] += M * cur[l1]
        for name, f in flux.items():
            push(state["l"], name, f)
        for e in self.diodes:
            vd = e["vd"]
            q, _ = diode_charge(vd, diode_iv(vd, e["p"]["is"], e["nvt"]), e["p"])
            push(state["d"], e["name"], q)

    def _sample(self, x, t):
        vals = []
        for kind, args in self.net.prints:
            if kind == "v":
                a = args[0]
                b = args[1] if len(args) > 1 else "0"
                vals.append(self.v(x, self.net._node(a, "", {})) - self.v(x, self.net._node(b, "", {})))
            else:
                vals.append(x[self.branch[args[0]]])
        return vals


def main(argv):
    text = open(argv[1], encoding="latin-1").read()
    net = Netlist(text)
    ckt = Circuit(net)
    times, rows = ckt.run()
    head = ["time"] + [f"{k}({','.join(a)})" for k, a in net.prints]
    head = [f'"{h}"' if "," in h else h for h in head]
    out = [",".join(head)]
    for t, r in zip(times, rows):
        out.append(",".join([f"{t:.9e}"] + [f"{v:.9e}" for v in r]))
    sys.stdout.write("\n".join(out) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
