# Modules and Imports

A Larkin program is a set of modules. **One module is one `.lk` file**, and the
file path (relative to the entry file's directory) defines the module path.
Modules are compiled independently and linked together, which is also the unit of
incremental caching.

## 1. Module paths

The entry file named by `project.yml` (`entry: src/main.lk`) lives in the project's
**source root**. The module path of a file is the path relative to that root,
without the `.lk` extension, with `/` replaced by `::`.

| File | Module path |
|---|---|
| `src/main.lk` | `main` |
| `src/util/math.lk` | `util::math` |
| `src/util/text/ascii.lk` | `util::text::ascii` |

The entry module *is* the root module; there is no special `crate` or `self`
prefix. Path segments are identifiers, so a directory whose name is not a valid
identifier cannot be addressed. Module paths never contain `..`, and they may not
escape the source root — attempting to do so is **E5005**.

Top-level declarations are order-independent: a function may call a function
declared later in the same module, and structs/enums may refer to types declared
later.

## 2. Import forms

Larkin has two import forms.

### 2.1 Path import

```larkin
import util::math
import util::text::ascii
import util::math as m
```

`import a::b::item` is resolved as follows:

1. If `a/b/item.lk` exists relative to the source root, it imports that **module**
   and binds it under the last segment (`item`). Use it qualified:
   `item::function()`.
2. Otherwise `item` is looked up as an **exported item** of module `a::b` and
   imported directly.

The alias form `import path as name` always binds the result under `name`.

```larkin
import util::math
import util::text::ascii as ascii

fn main() -> Void {
    println(str(math::abs(-3)))
    println(ascii::upper("hi"))
}
```

### 2.2 Named import

```larkin
import { abs, sign as sign_of } from util::math
```

Every listed name must be **exported** by the named module. `x as y` renames the
item locally. After a named import the function is used unqualified:

```larkin
import { abs } from util::math

fn main() -> Void {
    println(str(abs(-3)))
}
```

### 2.3 Export

Only declarations marked `export` are visible to other modules:

```larkin
export fn abs(n: Int) -> Int {
    if n < 0 { -n } else { n }
}

fn private_helper() -> Int { 0 }   // invisible outside this file
```

`export` applies to functions, structs, enums and traits. Items not exported are
private to their module: importing or naming them from another module is
**E5007** (private import) or **E2013** (private item).

## 3. Resolution and diagnostics

| Situation | Code |
|---|---|
| module file does not exist | **E0502** module not found |
| imported name is not exported by the module | **E0503** imported name not found |
| two imports bind the same name | **E0504** duplicate import |
| the import graph has a cycle | **E0501** circular import |
| malformed path (`::a`, `a::`, `a..b`, outside root) | **E5005** invalid module path |
| two imports bind one unqualified name | **E5006** ambiguous import |
| importing a non-exported item | **E5007** private import |

`E0501` prints the full import chain, for example `main -> util::a -> util::b ->
util::a`, plus labels on the imports that close the cycle.

## 4. Name resolution

Resolution proceeds in this order for each module:

1. collect its own top-level declarations (two passes, so order does not matter),
2. bind imports,
3. resolve locals and parameters inside function bodies (innermost scope wins).

Consequences:

* A local binding shadows a module-level function of the same name; this is
  normally a mistake and produces warning **W0005**.
* Two modules may declare the same name; only the *imported* names can collide,
  and that is what `E0504`/`E5006` report.
* Private items of the current module are as visible as exported ones inside the
  module itself.

## 5. Cycles

Modules must form a DAG. Circular imports are rejected:

```text
src/main.lk          import util::a
src/util/a.lk        import util::b
src/util/b.lk        import util::a      // E0501 here
```

Fix a cycle by moving the shared declarations into a third module that both sides
import:

```text
src/main.lk          import util::model, util::a
src/util/model.lk    (no imports from a or b)
src/util/a.lk        import util::model
src/util/b.lk        import util::model
```

Interfaces make this cheap: a module's exported signatures are collected before
its bodies are checked, but a cycle is still not a valid compilation order and is
refused rather than turned into a partial build.

## 6. Entry module rules

The module named by `entry` is the root of the import graph. It must define:

```larkin
fn main() -> Void {
    // program entry point
}
```

Missing `main` is **E2016**. `main` takes no parameters and returns `Void`. It is
called once by the VM after all modules' top-level declarations have been
registered.

## 7. Complete example

```text
hello/
  project.yml
  src/main.lk
  src/util/math.lk
  src/util/text.lk
```

`src/util/math.lk`:

```larkin
export fn abs(n: Int) -> Int {
    if n < 0 { -n } else { n }
}

export fn max(a: Int, b: Int) -> Int {
    if a > b { a } else { b }
}
```

`src/util/text.lk`:

```larkin
import util::math

export fn distance_label(a: Int, b: Int) -> Str {
    let d = math::abs(a - b)
    if d == 0 { "same" } else { "different" }
}
```

`src/main.lk`:

```larkin
import util::text
import { max } from util::math

fn main() -> Void {
    println(text::distance_label(3, 3))
    println(str(max(2, 7)))
}
```

```text
same
7
```

## 8. Module paths and the cache

Each module is a separate incremental unit. A module's cache key depends on its
own source hash and on the **interface hashes** of all transitive dependencies, so
editing a private helper in `util::math` recompiles `util::math` but leaves
`util::text` and `main` cached, because their view of `util::math` did not change.
Editing an `export fn` signature changes the interface hash and invalidates every
transitive dependent. See [incremental-build.md](incremental-build.md).


## 9. Import forms, directory modules and headers

Larkin accepts five import spellings. `::` and `.` are interchangeable in module
paths, and a directory module is a `mod.lk` file inside that directory:

```larkin
import util::math                    // bind `math`
import util::geo as g                // bind `g`
import { abs, sign } from util::math // bind `abs` and `sign`
import * from lib::strings           // bind every exported name
from util::math import abs as abs2   // bind `abs2`
```

Imports resolve relative to the importing file's directory, then the project
root (the directory containing `project.yml`), then declared dependency roots.
`path::to::module` maps to `path/to/module.lk`, or to `path/to/module/mod.lk`
when the file is missing.

Import errors are **E0501** (cycle, with the full chain), **E0502** (module not
found), **E0503** (missing or non-exported name) and **E0504** (two imports bind
the same local name; rename one with `as`).

### Header definitions and `.lki` files

A module may carry a companion `.lki` (Larkin Include) file next to it, and any
`.lk` file may start with `#let` header definitions. Both are collected before
lexing and are described in
[project-config.md](project-config.md#11-header-definitions-let).
