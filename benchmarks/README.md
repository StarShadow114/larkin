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
the table below is a template to fill in on the machine being measured.

## The programs

| Directory | What it measures | Expected output |
|---|---|---|
| `fib/` | Recursive `fib(25)` (242,785 calls) -- call overhead and integer arithmetic | `fib(25) = 75025` |
| `loop-sum/` | `for i in 0..1_000_000` -- range iteration and accumulator updates | `sum = 499999500000` |
| `array-push/` | `push`/`len`/index over a 100,000 element array | `len = 100000`, `sum = 4999950000` |
| `string-build/` | 200 bounded string concatenations, then indexing | `len = 2000`, `first = 97` |
| `recursion/` | 3,000 nested calls (below the 10,000 frame limit) | `sum_to(3000) = 4501500` |
| `struct-math/` | 100,000 struct allocations plus field/method access | `total = 10000000000` |

## Results

Measured with `python3 benchmarks/bench.py --runs 3`. Replace the placeholder
values with the numbers printed on your machine.

| Benchmark | Compile (ms) | VM run (ms) | Program output |
|---|---:|---:|---|
| `fib` | — | — | `fib(25) = 75025` |
| `loop-sum` | — | — | `sum = 499999500000` |
| `array-push` | — | — | `len = 100000; sum = 4999950000` |
| `string-build` | — | — | `len = 2000; first = 97` |
| `recursion` | — | — | `sum_to(3000) = 4501500` |
| `struct-math` | — | — | `total = 10000000000` |

Environment: `python: —  platform: —`.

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
