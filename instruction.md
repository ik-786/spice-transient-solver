# Write a SPICE transient simulator

Write `/app/tran.py`, a circuit simulator that runs the transient analysis of a SPICE netlist:

```
python /app/tran.py NETLIST > waveforms.csv
```

It must read the netlist, find the circuit's initial state, integrate it in time and print the
quantities of the `.print tran` line at every output step, as CSV.

`/app/docs/SPEC.md` describes the netlist subset, the output format and how results are graded.
`/app/examples` has two netlists with the waveforms ngspice produces for them.

Your simulator will be run on 20 other netlists: switching converters, rectifiers, CMOS logic,
filters, coupled inductors, controlled sources and subcircuits. Its waveforms are compared with
ngspice's, and every printed quantity of every netlist must stay within 1% of its range.

Use a single file, the Python 3.11 standard library and numpy only. There is no SPICE simulator in
the environment, and during grading every module the simulator imports must come from the standard
library or numpy.
