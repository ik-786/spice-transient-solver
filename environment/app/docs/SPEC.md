# Transient simulation of a SPICE netlist

## Interface

```
python /app/tran.py NETLIST
```

The program reads one SPICE netlist, runs its transient analysis and prints the waveforms to
standard output as CSV, then exits with status 0.

## Output

The first row is a header: `time` followed by every quantity of the `.print tran` line, in order,
written in lower case without spaces, exactly as `v(node)`, `v(node1,node2)` or `i(vname)`. A name
that contains a comma is quoted, as CSV requires:

```
time,v(out),"v(a,k)",i(vs)
0.000000000e+00,0.000000000e+00,1.250000000e+00,-2.500000000e-04
2.000000000e-08,...
```

There is one row for every multiple of `TSTEP` from 0 to `TSTOP`, inclusive (`TSTOP / TSTEP` is
always a whole number). The row at time 0 is the initial solution: the DC operating point, or with
`UIC` the initial conditions described below.

- `v(a)` is the voltage of node `a` against ground, `v(a,b)` the voltage of `a` against `b`.
- `i(vx)` is the current through voltage source `vx`, positive when it flows into the source's
  positive terminal, through the source, and out of its negative terminal (the SPICE convention: a
  source that delivers power has a negative current).
- Only top-level nodes and top-level voltage sources are printed.

## The netlist

The netlists use the SPICE3 syntax as ngspice 42 reads it, restricted to what is listed here.

- The **first line is the title** and is never parsed as anything else.
- Lines are case-insensitive. A line starting with `*` is a comment; `;` and `$ ` start a comment
  that runs to the end of the line. A line starting with `+` continues the previous line.
- **Numbers** may carry a scale factor: `T`=1e12, `G`=1e9, `MEG`=1e6, `K`=1e3, `M`=1e-3, `MIL`=25.4e-6,
  `U`=1e-6, `N`=1e-9, `P`=1e-12, `F`=1e-15. Letters after the number and its scale factor are units and
  are ignored (`10uF`, `4.7Kohm`, `5V`).
- `.param name=value ...` defines parameters, in order; a parameter can use the ones defined before
  it. A value written `{expression}` is evaluated with `+ - * / **`, parentheses, parameters and the
  functions `sqrt exp log abs sin cos`.
- Node `0` (or `gnd`) is ground.

| line | element |
|---|---|
| `Rname n1 n2 value` | resistor |
| `Cname n1 n2 value [IC=v]` | capacitor |
| `Lname n1 n2 value [IC=i]` | inductor (`IC` is the current from n1 to n2 through it) |
| `Kname L1 L2 k` | coupling between two inductors, mutual inductance `k*sqrt(L1*L2)`; the first node of each inductor is its dotted end |
| `Vname n+ n- [DC] value` or a source function | independent voltage source |
| `Iname n+ n- [DC] value` or a source function | independent current source; positive current flows from n+ through the source to n- |
| `Ename n+ n- nc+ nc- gain` | voltage-controlled voltage source |
| `Gname n+ n- nc+ nc- gm` | voltage-controlled current source, current from n+ through it to n- |
| `Fname n+ n- vctrl gain` | current-controlled current source, controlled by the current of voltage source `vctrl` |
| `Hname n+ n- vctrl r` | current-controlled voltage source |
| `Dname anode cathode model` | diode |
| `Mname d g s b model W=w L=l` | MOSFET |
| `Xname nodes... subckt` | subcircuit instance |

`.subckt name ports...` ... `.ends` define subcircuits, which may be nested. Nodes and elements
inside a subcircuit that are not ports belong to that instance only.

### Source functions

`PULSE(V1 V2 TD TR TF PW PER)`, `SIN(VO VA FREQ TD THETA PHASE)`, `EXP(V1 V2 TD1 TAU1 TD2 TAU2)` and
`PWL(T1 V1 T2 V2 ...)`, with the meanings and the defaults for omitted or zero parameters that
SPICE3 gives them. The `SIN` phase is in degrees.

### Device models

`.model name type (param=value ...)`, with the SPICE3 defaults for every parameter not given:

- `D`: the SPICE level 1 junction diode with `IS N RS CJO VJ M FC TT`.
- `NMOS`, `PMOS`: the level 1 (Shichman-Hodges) MOSFET with `VTO KP GAMMA PHI LAMBDA LD`, including
  the body effect and its drain-bulk and source-bulk junction diodes (saturation current `IS`). No
  model gives `TOX` or overlap capacitances, so MOSFETs have no capacitances of their own.

The circuit temperature is 27 C (also the nominal temperature) and every junction has `GMIN`=1e-12 S
in parallel.

### Analysis

`.tran TSTEP TSTOP [TSTART [TMAX]] [UIC]`; `TSTART` is always 0.

- Without `UIC` the transient starts from the DC operating point: capacitors open, inductors
  shorted, sources at their t=0 values. Some operating points need junction voltage limiting or
  continuation to converge.
- With `UIC` there is no operating point. At t=0 every capacitor holds its `IC` (0 if it has none)
  and every inductor carries its `IC` (0 if it has none).

## Grading

Your simulator is run on 20 netlists you have not seen. The expected waveforms come from ngspice 42,
run with tolerances ten times tighter than its defaults. For every printed quantity, let `range` be
its peak-to-peak value in the ngspice waveform, or a tenth of its largest magnitude if that is
larger. At every output instant your value must lie within `0.01 * range + 1e-9` of the ngspice
waveform at that instant or at the instant before or after it (so an edge that lands a fraction of an
output step early or late does not fail).

Every quantity of every netlist must pass. The program must use only the Python 3.11 standard
library and numpy: during grading every module it imports must come from one of them, and it may not
start processes. It has 300 seconds per netlist.
