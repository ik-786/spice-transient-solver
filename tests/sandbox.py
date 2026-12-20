"""Runs the candidate simulator with the standard library and numpy only.

    python -I sandbox.py /app/tran.py NETLIST

After the run, every imported module must come from the standard library or
from numpy (the simulator itself excepted), so a circuit simulator package
copied into /app or installed with pip cannot do the work. Starting processes
(an ngspice binary, say) and loading native libraries by hand are refused.
"""

import os
import runpy
import sys
import sysconfig

BLOCKED = ("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork",
           "ctypes.dlopen", "socket.connect")


def hook(event, args):
    if event.startswith(BLOCKED):
        raise RuntimeError(f"not allowed while grading: {event}")


def main():
    target = os.path.realpath(sys.argv[1])
    sys.argv = sys.argv[1:]
    roots = [os.path.realpath(sysconfig.get_paths()[k]) for k in ("stdlib", "platstdlib")]
    import numpy  # noqa: F401  (imported before the hook: numpy is allowed)
    preloaded = set(sys.modules)  # the interpreter's own start-up modules
    allowed = roots + [os.path.realpath(os.path.dirname(numpy.__file__))]
    allowed += [p + ".libs" for p in allowed[-1:]]
    sys.addaudithook(hook)
    try:
        runpy.run_path(target, run_name="__main__")
    except SystemExit as e:
        if e.code not in (0, None):
            raise
    finally:
        sys.stdout.flush()
        for name, mod in list(sys.modules.items()):
            if name in preloaded:
                continue
            path = getattr(mod, "__file__", None)
            if not path:
                continue
            real = os.path.realpath(path)
            if real in (target, os.path.realpath(__file__)):
                continue
            in_numpy = any(real.startswith(r + os.sep) for r in allowed[len(roots):])
            in_stdlib = any(real.startswith(r + os.sep) for r in roots) and not any(
                part in ("site-packages", "dist-packages") for part in real.split(os.sep))
            if not (in_numpy or in_stdlib):
                sys.stderr.write(f"module {name} ({path}) is not from the standard library or numpy\n")
                os._exit(3)


if __name__ == "__main__":
    main()
