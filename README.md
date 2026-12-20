# spice-transient-solver

[![CI](https://github.com/ik-786/spice-transient-solver/actions/workflows/ci.yml/badge.svg)](https://github.com/ik-786/spice-transient-solver/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.11-blue) ![format](https://img.shields.io/badge/format-Terminal--Bench%20%2F%20Harbor-lightgrey) ![license](https://img.shields.io/badge/license-MIT-lightgrey)

An agent benchmark task in the [Terminal-Bench](https://www.tbench.ai/) / Harbor format, from electronics:
write a SPICE transient circuit simulator from scratch, with the standard library and numpy only, whose
waveforms match ngspice on 20 hidden netlists.

![Reference simulator against ngspice on two hidden netlists](docs/waveforms.svg)

The agent gets a specification (`environment/app/docs/SPEC.md`), two example netlists with their ngspice
waveforms, and no circuit simulator. Its simulator is run on 20 hidden netlists: switching converters,
a rectifier with diode reverse recovery, CMOS logic, a transmission gate, an LC ladder filter, a
flyback transformer, a regulator, controlled sources, nested subcircuits and netlist syntax traps.
The expected waveforms come from **ngspice 42**, not from the reference solution. Every printed
quantity of every netlist must stay within 1% of its range of ngspice's waveform; one miss scores 0.

## Why it is hard

A circuit simulator is easy to sketch and hard to get right. Every hidden netlist is built around a
place where simulators go wrong:

- **The numerics.** Modified nodal analysis with Newton-Raphson on companion models is the easy part.
  The DC operating point of a diode clamp does not converge without junction voltage limiting. A
  trapezoidal integrator rings after the abrupt snap-off at the end of a diode's reverse recovery,
  and a fixed step either misses the snap or crawls through the whole run. Power converters switch
  in 15 ns inside 60 microsecond runs. An output instant and a source breakpoint a rounding error
  apart stall a careless stepper.
- **SPICE's own rules.** `M` is milli and `MEG` is mega, so a 4.7 milliohm current-sense shunt
  written `4.7M` is not 4.7 megohm. The first line is always the title, even when it reads like a
  resistor. A PULSE with no rise time rises in TSTEP, not instantly, and one with no width stays high
  until TSTOP. A SIN phase is in degrees and applies before the delay too. A PWL holds its first value
  before its first point. `i(V)` is positive into the source's + terminal. `UIC` starts every
  capacitor and inductor at its IC, or at 0.
- **Device models.** The level 1 MOSFET has a body effect, applies channel-length modulation in the
  linear region too, and is symmetric: in a transmission gate source and drain swap every cycle.
  The diode's transit time gives the reverse-recovery charge that decides when a rectifier turns
  off. Series resistance, depletion capacitance with the FC linearisation, coupled inductors with
  their dot convention, and the signs of all four controlled sources all show up in the waveforms.

## How it is graded

![How the task is graded](docs/grading.svg)

[`tests/test_outputs.py`](tests/test_outputs.py) runs `/app/tran.py` on each hidden netlist through
[`tests/sandbox.py`](tests/sandbox.py): every imported module must come from the standard library or
numpy and no process may be started, so neither a Python simulator package nor an ngspice binary can do
the work. [`tests/check.py`](tests/check.py) compares the CSV with ngspice's waveform: same columns,
same output instants, and every value within `1% of range + 1e-9` of the ngspice value at that instant
or the one before or after it. The one-step slack keeps a correct simulator whose switching edge lands
a fraction of a step away from ngspice's from failing; a missed rule shifts a whole waveform and fails
anyway.

[`dev/oracle.py`](dev/oracle.py) replaces each netlist's `.tran` and `.print` lines with an ngspice
control block that runs the same analysis with tolerances ten times tighter than ngspice's defaults
and a maximum step of TSTEP/50, interpolates onto the output instants and writes the printed
quantities. [`dev/make_data.py`](dev/make_data.py) runs it on every netlist; CI installs ngspice and
fails if any expected waveform moves by more than 1e-6 of its range.

## Hidden netlists

| netlist | what it exercises |
|---|---|
| `c01_buck_converter` | NMOS high-side switch with a floating gate drive, freewheel diode, LC filter, UIC, a `4.7M` (milliohm) shunt |
| `c02_reverse_recovery` | half-wave rectifier, diode TT = 2 us, abrupt snap-off every cycle |
| `c03_pulse_defaults` | PULSE sources with omitted rise, fall, width and period; a PULSE current source |
| `c04_damped_sine_phase` | SIN with delay, damping and a 60 degree phase into a band-pass RLC |
| `c05_exp_and_pwl` | EXP source with both time constants; PWL that starts late at a non-zero value |
| `c06_controlled_sources` | E, F, G and H sources with negative gains, a 0 V sense source |
| `c07_coupled_inductors` | coupled inductors with a reversed secondary, rectifier diode, snubber |
| `c08_uic_vs_op` | UIC with inductor and capacitor initial conditions, a node fed only by a current source |
| `c09_cmos_inverter_chain` | three inverters from a subcircuit, parameters, body effect, supply current |
| `c10_transmission_gate` | NMOS and PMOS pass transistors whose source and drain swap |
| `c11_nested_subcircuits` | nested subcircuits with internal nodes named like a top-level node |
| `c12_netlist_syntax` | continuations, `;` and `$` comments, mixed case, `4.7Kohm`, `0.1UF`, `1MH`, `2MEG` |
| `c13_current_mirror` | NMOS current mirror, channel-length modulation, a stepped load |
| `c14_diode_clamp_op` | stacked diode clamps whose operating point needs junction limiting |
| `c15_lc_ladder` | fifth-order LC low-pass ladder step response |
| `c16_source_direction` | current source polarity and the sign of `i(V)` for two sources in series |
| `c17_title_trap` | a title line that reads like a resistor |
| `c18_boost_converter` | boost converter start-up, Schottky diode, 40 microseconds of switching |
| `c19_param_expressions` | component values computed from chained `.param` expressions |
| `c20_pmos_ldo` | PMOS pass-element regulator, behavioural error amplifier, load and line steps |

## Validation

`python scripts/run_local.py --all` runs the verifier on the reference simulator, on no simulator and on
21 wrong simulators, each the reference with one edit
([`validation/wrong_solutions.py`](validation/wrong_solutions.py)). The reference passes every netlist:
its largest deviation from ngspice is 4% of the tolerance. No simulator and every wrong simulator
score 0.

| mistake | netlists it fails |
|---|---|
| `m_suffix_is_mega`: `M` read as mega | 8 of 20 |
| `meg_suffix_unknown`: `MEG` read as milli | 1 of 20 |
| `pulse_zero_edges`: omitted rise and fall taken as instant | 1 of 20 |
| `pulse_default_width_zero`: omitted pulse width taken as 0 | 1 of 20 |
| `sin_phase_in_radians` | 1 of 20 |
| `sin_before_delay_is_offset`: phase ignored before the delay | 1 of 20 |
| `pwl_zero_before_first_point` | 1 of 20 |
| `cccs_sign_flipped`: F source output reversed | 1 of 20 |
| `ccvs_sign_flipped`: H source polarity reversed | 1 of 20 |
| `current_source_reversed`: I source pushes into n+ | 5 of 20 |
| `source_current_sign`: `i(V)` reported as delivered current | 14 of 20 |
| `no_mutual_inductance`: K lines ignored | 1 of 20 |
| `uic_ignored`: always starts from the operating point | 2 of 20 |
| `no_transit_time`: no diode diffusion charge | 1 of 20 |
| `no_diode_series_resistance` | 3 of 20 |
| `no_body_effect` | 1 of 20 |
| `no_source_drain_swap`: MOSFET conducts one way only | 2 of 20 |
| `lambda_in_saturation_only`: channel-length modulation missing in the linear region | 1 of 20 |
| `subcircuit_nodes_global`: subcircuit internal nodes not local | 1 of 20 |
| `continuation_lines_dropped` | 1 of 20 |
| `title_line_parsed`: a title that reads like an element is parsed | 5 of 20 |

`python scripts/run_local.py --matrix` prints which netlists catch which mistake.

## The reference simulator

[`solution/tran.py`](solution/tran.py), about 900 lines of Python and numpy:

- a netlist reader with subcircuit flattening, parameters and expressions;
- modified nodal analysis with companion models for every element, and the SPICE level 1 diode and
  MOSFET with their junction charges and bulk diodes;
- Newton-Raphson with SPICE junction voltage limiting, and gmin and source stepping for the operating
  point;
- variable-step BDF2 (Gear) integration that steps onto every output instant and source breakpoint,
  restarts with backward Euler after each breakpoint, refines across short source edges and rejects
  steps that leave the linear extrapolation of the solution.

It runs each hidden netlist in 0.5 to 7 seconds.

## Layout

```text
instruction.md                 the task statement the agent sees
task.toml                      metadata and time limits
environment/Dockerfile         python:3.11-slim with pytest and numpy
environment/app/docs/SPEC.md   the specification
environment/app/examples/      two netlists and their ngspice waveforms
solution/tran.py               reference simulator (oracle)
solution/solve.sh              installs it as /app/tran.py
tests/test.sh                  runs the verifier, writes /logs/verifier/reward.txt (1 = pass)
tests/test_outputs.py          runs the simulator on each hidden netlist
tests/check.py                 compares a CSV with the ngspice waveform
tests/sandbox.py               standard library and numpy only, no processes
tests/data/                    hidden netlists and their ngspice waveforms
validation/wrong_solutions.py  the wrong simulators, as exact edits of the reference
dev/circuits/                  the hidden netlists (sources of tests/data)
dev/oracle.py                  runs a netlist through ngspice
dev/make_data.py               builds and checks every expected waveform
scripts/run_local.py           runs the task without Docker
```

## Running it

With Docker:

```bash
docker build -t task-env environment
# reference simulator, expect 1
docker run --rm -v "$PWD/tests:/tests" -v "$PWD/solution:/solution" task-env \
  bash -c "bash /solution/solve.sh && bash /tests/test.sh; cat /logs/verifier/reward.txt"
# no simulator, expect 0
docker run --rm -v "$PWD/tests:/tests" task-env bash -c "bash /tests/test.sh; cat /logs/verifier/reward.txt"
```

Without Docker (Python 3.11, numpy and pytest), from the repository root:

```bash
python scripts/run_local.py --oracle
python scripts/run_local.py --solution my_simulator.py
python scripts/run_local.py --all
python scripts/run_local.py --matrix
```

Rebuilding the expected waveforms needs ngspice 42 (`apt install ngspice` on Ubuntu 24.04):

```bash
python dev/make_data.py --check
```

## Notes

- The hidden netlists, their waveforms and the reference simulator are public in this repository, so
  the task suits demonstration and agent development, not contamination-free evaluation. For a
  private benchmark, keep `tests/data/`, `dev/circuits/`, `solution/` and `validation/` out of any
  public copy.
- The netlist subset leaves out what would make the expected waveforms depend on ngspice internals
  rather than on SPICE itself: no BSIM models, no MOSFET Meyer capacitances, no diode breakdown, no
  temperature sweeps.

## Related

- [comtrade-fault-location](https://github.com/ik-786/comtrade-fault-location): find a transmission
  line fault from a COMTRADE disturbance record.
- [bit-exact-cfd-speedup](https://github.com/ik-786/bit-exact-cfd-speedup): make a Navier-Stokes solver
  4.5x faster with bit-identical output.
- [can-dbc-decoder-task](https://github.com/ik-786/can-dbc-decoder-task): decode CAN and J1939 traces
  with a DBC file.

## License

MIT
