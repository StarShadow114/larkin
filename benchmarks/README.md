# Larkin benchmarks

Six small, deterministic programs that exercise the hot paths of the
bytecode VM: function calls, integer loops, array mutation, string
concatenation, deep recursion and struct access.

Each benchmark is a self-contained Larkin project (`project.yml` + `src/main.lk`)
and prints a checksum so a wrong result is immediately visible.

## How to run

From the repository root:

```bash
python3 benchmarks/bench.py              # all benchmarks, 3 repetitions
python3 benchmarks/bench.py --runs 5     # more repetitions (best is reported)
python3 benchmarks/bench.py --only fib   # one benchmark
```

`bench.py` measures two things separately:

* **Compile (ms)** -- a cold `larkin build <dir> --target vm` with the
  incremental cache removed first (full compile including interpreter start-up).
* **VM run (ms)** -- the produced bytecode bundle is loaded and executed
  in-process with `larkin.vm.VM`, so this excludes compilation and process
  start-up and measures the VM itself.

The **best** of the repetitions is reported. Numbers are machine dependent;
the table below was produced on the reference machine.

## The programs

| Directory | What it measures | Expected output |
|---|---|---|
| `fib/` | Recursive `fib(25)` (242,785 calls) -- call overhead and integer arithmetic | `fib(25) = 75025` |
| `loop-sum/` | `for i in 0..300_000` -- range iteration and accumulator updates | `sum = 44999850000` |
| `array-push/` | `push`/`len`/index over a 100,000 element array | `len = 100000`, `sum = 4999950000` |
| `string-build/` | 200 bounded string concatenations, then indexing | `len = 2000`, `first = 97` |
| `recursion/` | 3,000 nested calls (below the 10,000 frame limit) | `sum_to(3000) = 4501500` |
| `struct-math/` | 100,000 struct allocations plus field/method access | `total = 10000000000` |

## Results

Measured on 2026-12-11 with `python3 benchmarks/bench.py --runs 2` on the
reference machine: **Android phone (aarch64) running Ubuntu 24.04 under proot,
Python 3.12.15, linux**. The environment was otherwise idle; times are the
minimum of two repetitions and are wall-clock milliseconds.

| Benchmark | Compile (ms) | VM run (ms) | Program output |
|---|---:|---:|---|
| `array-push` | 327.0 | 1968.9 | `len = 100000; sum = 4999950000` |
| `fib` | 330.2 | 2225.5 | `fib(25) = 75025` |
| `loop-sum` | 293.1 | 2053.5 | `sum = 44999850000` |
| `recursion` | 338.3 | 31.3 | `sum_to(3000) = 4501500` |
| `string-build` | 319.7 | 1.5 | `len = 2000; first = 97` |
| `struct-math` | 308.8 | 1731.4 | `total = 10000000000` |

Environment: `python: 3.12.15  platform: linux (Android proot, aarch64)`.

## Notes

* The VM is a Python stack machine; these numbers benchmark the *reference
  implementation*, not machine code. See `README.md` for the honest statement
  that the `native` target is a self-contained Python zipapp, not an LLVM
  backend.
* `Int` arithmetic in Larkin wraps at 64 bits and division truncates toward
  zero; the programs only use operations that are well defined.
* Build artefacts (`build/`, `.larkin-cache/`) are ignored by `.gitignore`.
* Keep every benchmark well under five seconds on a phone-class machine; raise
  the work per program only together with the benchmark description above.
