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

`export` applies to functions, structs, enums, traits and **classes**. Items not
exported are private to their module: importing or naming them from another
module is **E5007** (private import) or **E2013** (private item). Classes can be
exported, imported, constructed, used as types and subclassed across modules —
see section 10.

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

Imports resolve relative to the importing file's directory, then the source
root, then the project root, then extra roots (test directories and the bundled
`stdlib/`). A path whose first segment is an installed package or a declared
`dependencies:` entry resolves inside that package/dependency root instead (see
section 11). `path::to::module` maps to `path/to/module.lk`, or to
`path/to/module/mod.lk` when the file is missing.

Import errors are **E0501** (cycle, with the full chain), **E0502** (module not
found), **E0503** (missing or non-exported name) and **E0504** (two imports bind
the same local name; rename one with `as`).

### Header definitions and `.lki` files

A module may carry a companion `.lki` (Larkin Include) file next to it, and any
`.lk` file may start with `#let` header definitions. Both are collected before
lexing and are described in
[project-config.md](project-config.md#11-header-definitions-let).

## 10. Exporting and importing classes

Classes follow the same export rules as functions and types: a class is visible
to other modules only when declared `export class`. All five import forms bind
classes, and a class name can be used in type annotations, parameters, return
types, constructor calls and base-class lists. The same rules apply to classes
exported by package modules (for example `mathx::Shape`).

```larkin
// lib.lk
export class Animal {
    let name: Str

    fn init(name: Str) -> Void {
        self.name = name
    }

    fn speak(self) -> Str { "..." }
}

export class Dog(Animal) {
    fn init(name: Str) -> Void {
        super.init(name)
    }

    fn speak(self) -> Str { "woof" }
}
```

```larkin
// main.lk
import lib

class Cat(lib::Animal) {
    fn init(name: Str) -> Void {
        super.init(name)
    }

    fn speak(self) -> Str { self.name + ": meow" }
}

fn describe(animal: lib::Animal) -> Str {
    animal.speak()
}

fn main() -> Void {
    let dog = lib::Dog("rex")
    let cat = Cat("tom")
    println(dog.speak())          // woof
    println(describe(dog))        // woof: virtual dispatch through the base type
    println(describe(cat))        // tom: meow: inherited field `name` via `self`
    let plain = lib::Animal("a")
    println(describe(plain))      // ...
}
```

Import forms for classes:

```larkin
import lib                                 // lib::Animal(...), lib::Dog(...)
import lib as l                            // l::Animal(...), l::Dog(...)
import { Animal, Dog } from lib            // Animal(...), Dog(...)
from lib import Animal                     // Animal(...)
import lib::Animal                         // binds the class `Animal` directly
import * from lib                          // binds every exported class and item
```

* **Constructors**: call the class — `lib::Animal("a")`, `l::Animal("a")` or
  `Animal("a")` after a named import. The `init` function is the constructor.
* **Types**: use a qualified (`lib::Animal`) or imported name in annotations,
  parameter types and return types.
* **Subclassing**: a local class may extend an imported class, written as
  `class Cat(Animal)` after a named import or `class Cat(lib::Animal)` with a
  qualified name. `super.init(...)` and `super.method(...)` call the base
  implementation; inherited fields are visible through `self` in subclasses.
* **Virtual dispatch**: overriding a method in a subclass and calling it through
  a base-typed reference (`let a: lib::Animal = dog; a.speak()`) calls the
  subclass implementation.
* **Limits**: generic classes, multiple inheritance and trait objects remain
  unsupported; a class implements traits with `impl Trait for Class` as in a
  single module.

**Static calls and teams.** Importing a class also makes its static methods
available (methods that do not use `self`/`super` and are not `init`):
`lib::MathUtil::square(4)` with `import lib`, or `MathUtil::square(4)` after a
named import; static calls are inherited by subclasses (`Sub::square(4)`).
A `team` is exported and imported exactly like a class (`export team`), and its
functions are called as `Team::fn(...)` or `lib::Team::fn(...)`; see
[language-reference.md](language-reference.md) sections 21–23. `team`,
`together` and `share` are reserved keywords.

## 11. Packages and the package namespace

Third-party packages installed by [`lmm`](lmm.md) are imported through their
**package name** as the first module-path segment. A package `<pkg>` exposes:

| File in the package | Module path |
|---|---|
| `src/mod.lk` | `<pkg>` (the package root module) |
| `src/foo.lk` | `<pkg>::foo` |
| `src/foo/bar.lk` | `<pkg>::foo::bar` |
| `src/foo/mod.lk` | `<pkg>::foo` |

All five import forms work with packages, and classes can be imported and
subclassed exactly as local classes (section 10):

```larkin
import mathx                              // mathx::abs(...)
import mathx as m                         // m::twice(...)
import mathx::text                        // text::shout(...)
import { Shape, Circle } from mathx::shapes
import * from mathx::shapes               // Shape, Circle
from mathx::shapes import Circle          // Circle
```

Imports **inside** a package use the full package path; for example
`mathx/src/text.lk` starts with `import mathx` to reach the package root module.

Resolution order: if the first segment of an import path is the name of an
installed package or a declared `dependencies:` entry, the rest of the path is
looked up inside that root; otherwise the import is searched in the importing
file's directory, then the source root, then the project root, then extra roots
(test directories and the bundled `stdlib/`). Declared packages are installed
into `.larkin-venv/` before module discovery, so a missing package is reported as
an `E12xx` package-manager diagnostic rather than as an `E0502` import error.
`.larkin-venv/` is not part of the project source tree: the LSP directory scan
skips it, `larkin fmt` skips it, and `larkin new` writes `.larkin-venv/` into
`.gitignore`. See [lmm.md](lmm.md) for the package format, registry and
commands.
