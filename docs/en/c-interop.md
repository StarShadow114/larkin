# C and C++ Interoperability

Larkin talks to C on **both** compiler lines, without giving up any part of the
existing ecosystem. The Python line reaches already-built shared libraries
through `std::py` and Python's standard-library `ctypes`; the C++ line emits a
relocatable ELF object that a normal C toolchain links into a native program.

## 1. Two paths, one ABI

| | Python line (`./bin/larkin`) | C++ line (`larkin-cpp`) |
|---|---|---|
| Entry | `import std::C` | `extern "C" fn name(...) -> T` |
| Mechanism | `std::py` + `ctypes` | ELF64 ET_REL + system linker |
| Output | VM run | native executable or kernel |
| Needs a C compiler | no (only a `.so`) | yes, for the linking step |

Both use the same C integer/pointer conventions. Nothing here changes the
language users write on the Python line, and nothing removes `std::py`.

## 2. `std::C` on the Python line

`stdlib/std/C.lk` is a normal Larkin module. It wraps `ctypes` through the
existing bridge, so it adds no third-party dependency and no new builtins:

```larkin
export fn load(path: Str) -> Any
export fn symbol(lib: Any, name: Str) -> Any
export fn argtypes(target: Any, types: [Any]) -> Void
export fn call_i64(target: Any, args: [Any]) -> Int
export fn abs(value: Int) -> Int
```

`load` calls `ctypes.CDLL`, `symbol` is `getattr`, `argtypes` sets the C
argument types, and `call_i64` declares a 64-bit result before calling through
`py::call_value`. A minimal program:

```larkin
import std::C

fn main() -> Void {
    println(str(C::abs(-42)))   // 42, from libc's abs
}
```

`C::abs` loads `libc.so.6`, sets `c_int64` argtype and restype, and calls the C
function. The result crosses back as a Larkin `Int`. CI verifies this with
`cpp/tests/c-bridge/py_smoke.lk`.

## 3. `extern "C" fn` on the C++ line

A declaration (no body) marks a symbol as belonging to the C ABI:

```larkin
extern "C" fn c_add(a: Int, b: Int) -> Int
extern "C" fn c_show(value: Int) -> Void

fn main() -> Void {
    c_show(c_add(20, 22))
}
```

The checker records the name as `extern_c`, codegen emits a `CALL` with an
`extern::` prefix, and `emit-obj` turns it into a `call rel32` plus an
`R_X86_64_PLT32` relocation. `extern` stays an identifier in the token stream,
so the frozen Python oracle's `dump-tokens` output is unchanged.

## 4. `emit-obj` and the linker

```sh
larkin-cpp emit-obj cpp/tests/c-bridge/main.lk -o main.o
gcc -c -O2 cpp/tests/c-bridge/bridge.c -o bridge.o
gcc bridge.o main.o -o cbridge
./cbridge            # c_show: 42
```

The object is ELF64 `ET_REL` / `EM_X86_64` with `.text`, `.rodata`,
`.rela.text`, `.symtab`, `.strtab` and `.shstrtab`. It exports `larkin_main`
(`STT_FUNC`, global), declares `c_add` / `c_show` as undefined globals, and
uses two relocation kinds:

`R_X86_64_64` (type 1) for `movabs` immediates that point at `.rodata`, with
the section symbol and the offset as addend; `R_X86_64_PLT32` (type 4) for
`call rel32` to an extern symbol, with addend `-4`.

Calls follow SysV AMD64: up to four integer arguments in `rdi`, `rsi`, `rdx`,
`rcx`, stack aligned to 16 bytes before `call`, result in `rax`. `larkin_main`
ends with a plain `ret`, not `SYS_exit`, so the C `main` keeps control.

## 5. Type mapping

| Larkin | C | Note |
|---|---|---|
| `Int` | `int64_t` | first four args in registers |
| `Bool` / `Char` | integer | folded value |
| `Str` | `const char *` | NUL-terminated in `.rodata` |
| `Void` | `void` | no result used |
| `Any` | opaque handle | Python-line ctypes only |

`call_i64` is the supported return path on the Python line; on the C++ line the
extern declaration's return type is recorded by the checker but the AOT subset
does not yet convert arbitrary C return values into Larkin values.

## 6. Boundaries

The C++ interop path currently supports constant arguments, up to four integer
parameters per extern call, string constants in `.rodata` and direct printing
through `SYS_write`. User-defined function bodies, locals, control flow,
struct-by-value, callbacks, varargs and C++ name mangling are not in this
subset; `emit-elf` still emits zero-dependency freestanding executables for all
six earlier targets. A C call is outside the VM: there are no bounds checks,
no diagnostics and no crash isolation, so only trusted libraries should be
loaded.

See [What's new in v0.3.1](version/v0.3.1.md) for the phase history and
[The standard library](stdlib.md) for the other modules.
