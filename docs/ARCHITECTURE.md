# Larkin — Internal Architecture & Team Contract

This document is the **single source of truth** for subsystem boundaries. Every
module's public API, the AST semantic-annotation contract, the bytecode ISA, the
cache-object format and the diagnostic-code catalog are fixed here. Change this
file *before* changing an interface.

> Route decision (recorded in `README.md`): **A — self-hosted bytecode VM**.
> The compiler is written in **Python 3.12, standard library only** (zero
> third-party dependencies; the bundled YAML subset parser exists for exactly
> that reason). The VM is a stack machine implemented in Python. The `native`
> target emits a self-contained executable Python zipapp embedding the VM and
> bytecode; it is *not* machine code, which is documented honestly.

## 1. Repository layout

```
larkin                          launcher script (python3 -m larkin)
larkin/
  __init__.py  __main__.py  cli.py
  span.py        Span (frozen)
  tokens.py      Token + keyword tables
  lexer.py       tokenize()
  ast.py         full AST (dataclasses)
  parser.py      Parser -> Module AST
  typesys.py     Type model + serialization
  checker.py     name resolution + type checking -> annotations + Interface
  bytecode.py    ISA constants + Instruction codec + SerializedProgram/Unit
  codegen.py     annotated AST -> unit bytecode
  vm.py          stack VM + builtins + runtime errors
  modules.py     module discovery/import resolution/topological order
  project.py     project.yml model (dataclasses + validation + defaults)
  incremental.py cache keys, manifest, lock, unit cache
  diag.py  i18n.py  yamlparse.py   diagnostics / localisation / YAML
  fmt.py         formatter
messages/en.yml  messages/zh.yml
docs/en/*.md docs/zh/*.md
tests/…  examples/…  benchmarks/…  ci/…
```

## 2. Compilation pipeline

```
source files
  -> modules.discover(entry)          # import graph, cycle detection, topo order
  -> header.preprocess_file          # #let headers + companion .lki, BEFORE lexing
  -> lexer.tokenize -> parser.parse   # per file (fresh parse is cached too)
  -> incremental.plan                  # cache key per unit
  -> checker.check(module, dep interfaces)   # writes semantic annotations
  -> codegen.compile_module(annotated AST, interfaces)  # unit bytecode
  -> incremental.store (only on miss)
  -> linker: combine unit bytecode, clone generic instantiations  (gateway.py? -> in incremental/build)
  -> vm.run(program)  |  incremental.package(program)  # native=zipapp, vm=bundle
```

Each **module = one `.lk` file = one compilation unit**.  `project.yml` `entry`
determines the root module; the module path is the file path relative to the
project's source root (directory containing the entry file), without `.lk`,
with `/` replaced by `::`.  `src/main.lk` → module `main`; `src/util/str.lk` →
module `util::str`.

## 3. AST semantic annotations (checker → codegen contract)

The checker mutates nodes in place. Codegen must only rely on the attributes
below; if it needs more, this document is updated first.

| Node | Attributes |
|---|---|
| every `Expr` | `.type: typesys.Type` |
| `Var` | `.binding_kind: "local"\|"fn"\|"builtin"`; `.fn_name: str` when fn/builtin |
| `Path` | `.binding_kind: "fn"\|"type"\|"enum_variant"\|"builtin"`; `.fn_name: str`; `.resolved_type: Type` for type; for `enum_variant`: `.enum_type_name`, `.variant_tag`; parser may add dynamic `.type_args` (list) |
| `Call` | `.call_kind: "fn"\|"builtin"\|"method"\|"value"\|"enum_variant"`; `.target_name: str` (qualified `mod::fn`, builtin name without prefix, or `""` for value/enum calls); `.mono_args: list[Type]` (concrete args of the callee's type params, may be empty); `.mono_key: str` (qualified specialised name, only when every type argument is concrete); `.is_method_call: bool`; `.receiver_type: Type|None`; for `enum_variant`: `.enum_type_name`, `.variant_tag`, `.payload_count`; checker may also set `.value_call: bool` for calls through function-typed values |
| `FieldAccess` | `.field_index: int` when a struct field; `.tuple_index: int` for tuple `.N` access; `.method_name: str` when the callee of a `.method(...)` call; `.resolved_method: str` when resolved standalone; parser may add dynamic `.type_args` (list) for `value.method[Type](...)` |
| `StructLit` | `.type_name: str` (qualified); `.struct_type: Type`; `.field_order: list[str]` |
| `Cast` | `.cast_kind: str` in `int_float,float_int,int_char,char_int,int_int,float_float`; `.target_type: Type`; `.safe: bool` for `as?` with `.test_desc` |
| `TypeTest` | `.target_type: Type`; `.test_desc: list` runtime descriptor for `is` / `is not` / `not is` |
| `StructPatField` | `.field_index: int` resolved against the subject struct layout |
| `ForExpr` | `.pattern: Pattern\|None` for destructuring `for` loops |
| `EnumPat` | `.tag: int`; `.enum_type_name: str` (qualified) |
| `MatchExpr` | `.subject_type: Type` |
| `FnDecl` | `.qualified_name: str`; `.param_types: list[Type]`; `.ret_type: Type`; `.generic: bool`; `.is_method: bool`; `.trait_name: str|None`; `.receiver_type: Type|None` |
| `StructDecl` | `.qualified_name: str`; `.field_names: list[str]`; `.field_types: list[Type]`; `.generic: bool` |
| `EnumDecl` | `.qualified_name: str`; `.variant_names: list[str]`; `.variant_tags: dict[str,int]`; `.variant_payloads: dict[str,list[Type]]`; `.generic: bool` |
| `TraitDecl` | `.qualified_name: str`; `.method_sigs: dict[str, FnSig]` |
| `ImplDecl` | `.type_name: str` (qualified); `.trait_name: str|None` |
| `TypeExpr` | `.resolved_type: Type` (also on type arguments; includes the TypeExpr of `StructLit`) |
| declarations | parser attaches dynamic `.directives: list[Directive]` (e.g. `#cfg`); checker/codegen skip inactive declarations |
| `ForExpr` | `.iter_kind: "array"\|"str"\|"range"` |

Generic instantiation: codegen may only compile **fully concrete** bodies. When
a `Call`/`StructLit` has `.mono_args`, codegen emits a call to `.mono_key`
(`mod::name$Int$Str`). Generic function *templates* are compiled once per
defining module under a template name and cloned at link time for every
instantiation found in any unit (see §8). Since runtime values are dynamically
tagged, specialised bodies are structurally identical; they still exist as
distinct functions — this is monomorphisation, not erasure (documented in
`docs/zh/generics.md`).

## 4. Type model (`typesys.py`)

Frozen dataclasses, hashable, `type_to_str`, `type_to_json`, `type_from_json`:

```
PrimType(name)            # Int Float Bool Char Str Void Any  (+ internal "Range")
ArrayType(elem)
TupleType(items: tuple)
FnType(params: tuple, ret)
NamedType(name, args: tuple)   # qualified name, e.g. "util::Pair"
OptionalType(inner)
SubType(base, path)            # Int::Signed, Foo::Bar (no runtime representation)
TypeVar(name)                  # generic parameter inside generic bodies
ErrorType()                    # poison type, suppresses cascades
RangeType()                    # internal, only valid as `for` iterable
```

`type_to_str`: `Int`, `[Int]`, `(Int, Str)`, `fn(Int) -> Bool`, `Pair[Int, Str]`,
`Int?`, `T`, `Int::Signed`. `SubType` upcasts implicitly to its base and to any
declared prefix of its path; downcasts require `as` (E0711 for implicit
attempts). No implicit numeric conversions (`Int`/`Float` mismatch is E3002).
`Any` accepts every value for building builtins (`print`), but operations on
`Any` other than passing/printing are E3003.

`Interface` / `FnSig` / `StructSig` / `EnumSig` / `TraitSig` / `ImplSig` live in
`typesys.py` and must support `to_json()/from_json()`; interface JSON is stored
in the incremental cache and hashed for dependency invalidation (§8).

```python
@dataclass(frozen=True) class FnSig:
    name: str                 # unqualified
    type_params: tuple[str, ...]
    params: tuple[Type, ...]
    ret: Type
    is_method: bool = False
    receiver_type: Type | None = None
    trait_name: str | None = None
@dataclass class GlobalDecl:
    name: str; mutable: bool; type: TypeExpr | None; init: Expr | None
    lazy: bool; span: Span
@dataclass class Interface:
    module: str
    functions: dict[str, FnSig]      # exported only
    structs: dict[str, StructSig]    # exported only
    enums: dict[str, EnumSig]
    traits: dict[str, TraitSig]
    impls: list[ImplSig]             # signature-level only
```

## 5. Bytecode ISA (`bytecode.py`, `vm.py`)

Stack machine. An instruction is a JSON array `[op, ...args]`; jumps are
absolute instruction indices. A function:

```json
{"name":"main::add","file":"src/main.lk","params":2,"locals":3,
 "consts":[{"t":"int","v":1}],
 "code":[[6,0],[6,1],[26],[22]],
 "lines":[[2,5],[2,5],[2,8],[2,8]]}
```

Constants: `{"t":"int"|"float"|"str"|"char"|"bool"|"nil","v":...}`.
`lines[i] = [line, col]` of instruction `i` (for runtime traces).

| op | name | stack effect / args |
|---|---|---|
|0|HALT|stop program, exit 0|
|1|CONST c|push consts[c]|
|2|NIL|push nil sentinel|
|3|POP|-1|
|4|DUP|+1|
|5|SWAP|swap top two|
|6|LOAD_LOCAL i|push locals[i]|
|7|STORE_LOCAL i|pop → locals[i]|
|8|MAKE_ARRAY n|pop n → new list (source order)|
|9|INDEX|[obj, idx] → element (Str→Char)|
|10|INDEX_SET|[obj, idx, val] → nothing|
|11|SLICE flags|[obj, start?, end?] → new arr/Str; flags bit0 has_start, bit1 has_end|
|12|MAKE_TUPLE n|pop n → tuple|
|13|TUPLE_GET i|push item i|
|14|MAKE_STRUCT name, n|pop n → struct instance (fields in layout order)|
|15|FIELD_GET i|[obj] → field i|
|16|FIELD_SET i|[obj, val] → nothing|
|17|MAKE_ENUM name, tag, n|pop n payloads → enum value|
|18|ENUM_TAG|[enum] → Int tag|
|19|ENUM_GET i|[enum] → payload i|
|20|CALL name, argc|pop argc, push result; name `builtin::x` for builtins|
|21|CALL_VALUE argc|pop argc then callee value, push result|
|22|RETURN|pop return value, return from frame (Void → push nothing? see note)|
|23|JUMP t|ip = t|
|24|JUMP_IF_FALSE t|pop Bool; if false ip = t|
|25|JUMP_IF_TRUE t|pop Bool; if true ip = t|
|26..31|ADD SUB MUL DIV MOD POW|binary; Int/Int→Int (wrapping i64), Float/Float→Float, Str+Str concat (ADD only); other→R0008? (checker prevents)|
|32..34|NEG NOT BITNOT|unary|
|35..40|EQ NE LT LE GT GE|Int/Float/Char/Bool/Str/arrays/structs/enums by value; nil==nil true|
|41..45|BITAND BITOR BITXOR SHL SHR|Int only; SHL/SHR mask shift count to 0..63|
|46|CAST k|k: 0 int→float, 1 float→int (trunc), 2 int→char, 3 char→int, 4 int→int, 5 float→float, 6 subcategory↔base (identity)|
|47|UNWRAP|nil → R0001; else identity|
|48|ITER_NEW|[array/Str/Range] → iterator|
|49|ITER_NEXT t|[iter] → if exhausted: pop, jump t; else push elem (stack [iter, elem])|
|50|MAKE_RANGE|[start, end] → Range (Ints)|
|51|JUMP_IF_NOT_NIL t|peek top; if nil jump (without pop? no: pop) — used by `nil` patterns|
|52|GLOBAL_GET name|push module global `name` (NIL if uninitialized)|
|53|GLOBAL_SET name|pop → module global `name`|
|54|LAZY_GET name, thunk|one-shot lazy init: execute `thunk` on first access, cache result; E0801 on a dependency cycle|
|79|TYPE_IS desc|pop value → Bool; runtime type test (`is`/`is not`/`not is`); `desc` is a JSON descriptor such as `["class","mod::T"]`, `["struct",...]`, `["enum",...]`, `["array",inner]`, `["tuple",[...]]`, `["optional",inner]`, `["int"\|"float"\|"bool"\|"str"\|"error"\|"any"]`|
|80|SAFE_CAST desc|pop value → value if it matches `desc`, else nil (E3028 forbids untestable targets)|

v0.2 opcodes 55–78 (raise/error accessors, class construction/method calls,
pointers, `ADDR_FIELD`, etc.) are listed in `bytecode.py`; `OPCODE_NAMES` and
`OPCODE_OPERANDS` are authoritative and validated by `validate_bundle`.

Note: every function returns exactly one value (Void functions return the nil
sentinel); `RETURN` always pops one value.  Void calls leave `nil` on the stack
and codegen emits `POP` in statement position.

Builtins (`CALL "builtin::x"`): `print` (1 arg, no newline), `println`,
`eprintln`, `len` (Str/array → Int), `push` (mut array + elem → Void, returns
nil), `panic` (Str → runtime R0006), `assert` (Bool + optional Str → R0005),
`str` (any → Str), `int` (Float/Char/Int → Int), `float` (Int/Float → Float),
`cfg` (Str literal → compile-time constant; folded away by codegen).
Codegen pops results in statement position.

Module-level `let`/`mut` bindings live in a bundle-wide globals table
(`bundle["globals"]` = `[{name, mutable, lazy, thunk}]`). Non-lazy globals are
evaluated in module order before the entry function; lazy globals are evaluated
by `LAZY_GET` on first read. `UnitObject` carries the per-module metadata and
each global has a synthesized thunk function (`module::__init_<name>` /
`module::__lazy_<name>`).

## 6. Modules & imports (`modules.py`)

* Module path = file path relative to the project source root (entry file
  directory first, then project root for imports), without `.lk`, `/` → `::`.
* Import forms: `import a::b`, `import a::b as alias`,
  `import { x, y as z } from a::b`, `import * from a::b`,
  `from a::b import x, y`. `::` and `.` are interchangeable in module paths.
* Resolution order for `path::to::module`: importing module's root, project
  root, dependency roots. `path/to/module.lk` wins; otherwise the directory
  module `path/to/module/mod.lk`.
* Private (non-`export`) items are invisible across modules (**E0503**).
* Cycles: **E0501** with the full import chain; missing module **E0502**;
  missing/unexported name **E0503**; conflicting local import names **E0504**.
* Header definitions (`#let`, companion `.lki`) are collected by
  `header.preprocess_file` before lexing; the merged `CompileContext` supplies
  `head_define::test`, `head_define::entry`, `head_define::no_std`,
  `head_define::lang` and arbitrary `cfg("key")` values.
* A file marked with `head_define::test = <True>` may omit `main`; `larkin run`
  then reports **E0201** instead of crashing, and `larkin test` runs its
  `@test` functions. For runnable modules the entry function defaults to
  `main` and can be renamed with `head_define::entry`.

## 7. project.yml (`project.py`)

Defaults (also documented in docs/{en,zh}/project-config.md):

```yaml
name: my-project            # default: directory name
version: 0.1.0
authors: []                 # default []
description: ""             # default ""
lang: en                    # en|zh, default en
entry: src/main.lk          # default src/main.lk
output: build/my-project    # default build/<name>
compiler: {optimization: 2, debug_info: true, warnings_as_errors: false, target: vm}
dependencies: {}            # {name: {git: url, tag: v} | {path: relpath}}
incremental: {enabled: true, cache_dir: .larkin-cache, lock_timeout_ms: 5000}
format: {indent: 4, max_width: 100, trailing_comma: true}
test: {dir: tests, pattern: "*_test.lk"}
```

Unknown keys → **W0601** (warning, not error). Wrong type → **E0602** with
expected/actual types. Invalid enum/range → **E0603**. YAML syntax errors →
**E0611** with line, column and YAML path. Missing entry file → **E0604**.
`target` accepts `vm` | `native`.

## 8. Incremental compilation (`incremental.py`)

```
.larkin-cache/
  manifest.json        { "format": 1, "compiler": "0.1.0", "units": {unit: {key, deps, interface_hash, source_hash}} }
                       (deps = {dep_module: dep_interface_hash} incl. transitives)
  objects/<key>.json   serialized unit {interface, functions, structs, enums, deps}
  deps/<key>.d         JSON {"unit", "key", "deps": {module: interface_hash},
                        "interface_hash", "source_hash"}
  lock                 JSON {"pid": n, "time": "iso8601"}
```

Cache key = SHA-256 over, in order: a format tag (`larkin-cache-v2`); the
**module path** (so two modules with identical bytes never collide); compiler
version; optimization; debug_info; target; target triple (`sys.platform` +
machine); unit source content hash; sorted list of
`dep_module:dep_interface_hash` for **all transitive** deps. Interface hash =
SHA-256 of the canonical JSON of `Interface` (internals never affect
dependents; public signature changes do).
Lock: atomic `O_EXCL` create; content = PID + timestamp; timeout =
`incremental.lock_timeout_ms` → **E0610** (reports owner PID); stale PID
(`os.kill(pid,0)` fails) → clean + **W0610**. Released in `finally`.
`build --verbose` prints `[hit ] unit` / `[miss] unit  (reason)` for every unit.
Corrupted object → delete + **W0611** + recompile.

## 9. Error-code catalog (authoritative; messages must cover all codes)

**Lexical E0xxx**: E0001 unexpected character · E0002 unterminated string ·
E0003 invalid escape · E0004 invalid char literal · E0005 malformed number ·
E0006 unterminated block comment · E0007 integer out of range ·
E0008 invalid unicode escape · E0009 non-ASCII identifier.

**Syntax E1xxx**: E1001 expected token · E1002 unexpected token ·
E1003 expected expression · E1004 expected type · E1005 expected pattern ·
E1006 expected identifier · E1007 unclosed delimiter · E1008 mismatched
closing delimiter · E1009 multiple statements need `;` · E1010 invalid
assignment target · E1011 expected function body · E1012 invalid generic
parameter list · E1013 invalid attribute · E1014 invalid compiler directive ·
E1015 keyword used as identifier · E1016 stray `else`.

**Resolution E2xxx**: E2001 undefined variable · E2002 undefined function ·
E2003 undefined type · E2004 duplicate definition · E2005 assignment to
immutable binding · E2006 break outside loop · E2007 continue outside loop ·
E2008 return outside function · E2009 unknown field · E2010 missing struct
field · E2011 duplicate struct field · E2012 unknown enum variant ·
E2013 private item · E2014 duplicate parameter · E2015 unresolved method ·
E2016 missing `main` · E2017 `self` outside method · E2019 `guard` else must
exit · E2020 `defer` body cannot transfer control.  *Phase 2*: E0201 no entry
function in a test file.

**Types E3xxx**: E3001 type mismatch · E3002 no implicit numeric conversion ·
E3003 unsupported operator · E3004 condition must be Bool · E3005 wrong
argument count · E3006 argument type mismatch · E3007 not callable ·
E3008 not indexable · E3009 index must be Int · E3010 if-branch type mismatch ·
E3011 match-arm type mismatch · E3012 non-exhaustive match · E3013 type
annotation required · E3014 reassignment type mismatch · E3015 return type
mismatch · E3016 generic arity mismatch · E3017 `nil` requires optional type ·
E3018 unwrap of non-optional · E3019 trait method not implemented ·
E3020 trait used as type · E3021 not a struct · E3022 invalid cast ·
E3023 empty array needs annotation · E3024 pattern type mismatch ·
E3025 impl for foreign type · E3026 missing return value · E3027 unsupported
feature · E3028 runtime type test not supported for target type · E3029 tuple
index out of range.  *Phase 2*: E0710 undeclared type subcategory · E0711
illegal implicit subcategory conversion.

**Modules E5xxx**: E5005 invalid module path · E5006 ambiguous import ·
E5007 private import (all reserved in v0.1).  *Phase 2*: E0501 circular import ·
E0502 module not found · E0503 imported name missing/not exported · E0504
conflicting import name.  Legacy E5001 (I/O failure only), E5002–E5004 are
superseded by E0502–E0504 and no longer emitted.

**Config/build E6xxx**: E0601 project.yml not found · E0602 config type
mismatch · E0603 config value invalid · E0604 entry file missing · E0605
output path invalid · E0610 lock timeout · E0611 YAML syntax error.

**Headers/lazy (phase 2)**: E0701 malformed header · E0702 header value type
mismatch · E0801 lazy initialization cycle · E0802 unsupported `lazy` target ·
W0701 duplicate header key · W0702 unrecognized `head_define::*` key.

**Warnings W0xxx**: W0001 unused variable · W0002 unused import · W0003
unreachable code · W0004 unnecessary `mut` · W0005 shadowed variable ·
W0006 deprecated item · W0007 unused private function · W0008 unused
parameter · W0601 unknown project.yml field · W0602 unknown attribute ·
W0603 unknown directive · W0610 stale lock removed · W0611 corrupted cache
entry · W0612 cache version mismatch.

**Runtime R0xxx** (with stack trace): R0001 unwrap nil · R0002 index out of
bounds · R0003 division by zero · R0004 stack overflow · R0005 assertion
failed · R0006 panic · R0007 invalid slice bounds · R0008 dynamic type error
(defensive).

**E4xxx is reserved for a future borrow checker and is documented as not
implemented** (Larkin has no borrow checker; ownership is GC-free Python
semantics in the VM).

### Message-table keys

Every code has `title`, `explain`, `help`. Shared secondary labels live under
`labels:` in both `messages/en.yml` and `messages/zh.yml` with at least:
`defined_here, declared_here, previous_definition, first_used_here,
expected_because, imported_here, method_declared_here, trait_declared_here`.
Also required top-level keys: `footer.errors`, `footer.warnings`.

## 10. CLI contract (`cli.py`)

```
larkin build [PATH] [--verbose] [--release] [--target vm|native] [--lang en|zh] [--color auto|always|never]
larkin run   [PATH] [--lang …] [--release] [--target vm|native]
larkin check [PATH] [--verbose]
larkin fmt   [PATH] [--check] [--write]
larkin test  [PATH]
larkin new   NAME
larkin dump-tokens FILE
larkin dump-ast    FILE
larkin --version | --help
```

`PATH` = project root (contains project.yml) or a `.lk` file; default `"."`.
`larkin run` does not forward program arguments (there is no `argv` runtime
channel in route A); this is documented as not implemented.
Exit codes: 0 success, 1 compile/runtime error, 2 usage error, 3 internal
error. `--lang` beats project.yml beats `LARKIN_LANG` beats locale.

## 11. Ambiguities resolved by this implementation (documented in docs)

1. **Bracket disambiguation** — in expression position `[` is an array
   literal; after a primary expression `[` is postfix index/slice; for
   `Ident[` the parser first *speculatively* parses a comma-separated type
   argument list. It becomes a generic application **iff** the matching `]` is
   followed by `(`, `{` or `::`; otherwise the parser rolls back and parses
   index/slice. ≥10 boundary cases are documented in `docs/*/brackets.md`.
2. **Slice ranges are half-open** (`a[1..3]` = elements 1,2); **match range
   patterns are inclusive** (`1..9` matches 9) to satisfy the language
   specification's `1..9 => "single digit"` example. The difference is called
   out explicitly in the docs.
3. **`Str` indexing yields `Char`**; slicing yields a new `Str`; arrays slice
   by copy.
4. **Equality is structural** for arrays, tuples, structs, enums and Str.
5. `if` without `else` has type `Void`; with `else`, both branches must match
   (E3010).
6. Pattern bindings are immutable; `mut` is only for `let`-bound locals.
7. Integer arithmetic wraps at 64 bits (two's complement); `Int`/`Float`
   division by zero is R0003 (Int) / IEEE inf (Float).
8. Top-level declarations are order-independent (two-pass resolution);
   duplicate definitions are E2004.
9. Traits are statically dispatched; there is no `dyn Trait`. Impls must be in
   the module that declares the type (E3025). Trait bounds are not part of the
   syntax (E3027 if attempted).
10. `@test` functions are collected by `larkin test`; `@inline`/`@deprecated`
    are accepted (`@deprecated(msg)` triggers W0006 at call sites); unknown
    attributes are W0602.
11. `#cfg(...)` directives are parsed; the only active condition is
    `target` (`"linux"`, `"macos"`, `"windows"`); non-matching declarations are
    skipped before name resolution.

## 12. YAML subset (`yamlparse.py`)

Block mappings/sequences, quoted/plain scalars, block scalars, comments and
**single-line flow collections** (`{}`, `[]`, `{a: 1}`, `[1, 2]`) are
supported. Multi-line flow collections, anchors/aliases, tags and multiple
documents are rejected with a line/column/YAML-path error (E0611).

## 13. Formatting rules (`fmt.py`)

4-space indent (config `format.indent`), max width advisory, optional trailing
commas (`format.trailing_comma`), one space around binary operators, no space
inside `()[]`, space after `,`/`:`, `fn name(...) -> T {`, blank line between
top-level declarations. `fmt` is **token/line preserving**: comments and blank
lines survive, `fmt --check` exits 1 when a file would change.

## 13. File ownership (avoid write conflicts)

| Owner | Files |
|---|---|
| lead | README, ARCHITECTURE, larkin/{span,tokens,lexer,ast,diag,i18n,yamlparse}.py, codegen.py, cli.py, project.py, incremental.py, modules.py, launcher, pyproject, ci, packaging |
| parser | larkin/parser.py, tests/unit/test_parser.py |
| checker | larkin/typesys.py, larkin/checker.py, tests/unit/test_checker.py |
| vm | larkin/bytecode.py, larkin/vm.py, tests/unit/test_vm.py |
| docs | messages/en.yml, messages/zh.yml, docs/en/*, docs/zh/*, ci/check-messages.py |
| qa | tests/integration/*, tests/diag/*, tests/incremental/*, tests/concurrency/*, examples/*, benchmarks/*, ci/run-tests.sh |

Everyone may **read** every file. Only the owner writes a file; ask the Lead
before touching another owner's file.
