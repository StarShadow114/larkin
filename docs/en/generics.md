# Generics and Monomorphisation

Generic declarations let one definition serve several concrete types. Larkin
implements generics by **monomorphisation**: each concrete instantiation is
compiled into its own function (or its own nominal type), rather than being erased
or boxed at runtime.

## 1. Syntax

Type parameters are written between square brackets after the name:

```larkin
fn identity[T](value: T) -> T {
    value
}

struct Pair[A, B] {
    first: A,
    second: B,
}

enum Maybe[T] {
    Nothing,
    Just(T),
}

trait Container[T] {
    fn first(self) -> T
}
```

Calls and literals supply concrete type arguments, or let them be inferred:

```larkin
fn main() -> Void {
    let n = identity[Int](41)
    let s = identity("inferred")        // T inferred as Str
    let p = Pair[Int, Str] { first: 1, second: "one" }
    println(str(n) + " " + s)
}
```

If a type parameter cannot be inferred, the binding needs an annotation
(**E3013**). Supplying the wrong number of type arguments is **E3016**.

## 2. Monomorphisation in detail

A generic function is compiled **once per defining module** as a template. When a
compilation unit calls a generic function with concrete type arguments, the
checker records:

* `mono_args` — the concrete types, in declaration order, and
* `mono_key` — the specialized function name, for example
  `util::identity$Int` or `main::Pair$Int$Str`.

The linker then clones the template body for every `mono_key` found in any unit.
The result is one real bytecode function per instantiation. Because runtime
values are dynamically tagged, specialized bodies are structurally identical, but
they still exist as distinct functions — this is monomorphisation, not type
erasure.

Example:

```larkin
// src/util.lk
export fn identity[T](value: T) -> T { value }

// src/main.lk
fn main() -> Void {
    let a = identity[Int](1)
    let b = identity[Str]("one")
}
```

After linking there are two bytecode functions:

```text
util::identity$Int
util::identity$Str
```

The naming scheme is:

```text
<defining-module>::<generic-name>$<Arg1>$<Arg2>…
```

Type arguments are rendered with the standard type spelling: `Int`, `Str`,
`[Int]`, `Int?`, `Pair[Int, Str]`. Nested generic instantiations are flattened
into the name, so `identity[[Int]]` becomes `util::identity$[Int]` and
`identity[Pair[Int, Str]]` becomes `util::identity$Pair[Int, Str]`.

Generic **structs and enums** are nominal: `Pair[Int, Str]` and `Pair[Str, Int]`
are different types, and neither is the same as `Pair[Int, Int]`. A generic
struct's fields are laid out per instantiation. A generic enum's variants carry
payloads of the instantiated types.

## 3. Generic methods and impl blocks

An `impl` block may open the type's own parameters (`impl Box[T]`), which lets a
single block serve every instantiation:

```larkin
struct Box[T] {
    value: T,
}

impl Box[T] {
    fn get(self) -> T { self.value }

    fn replace(self, value: T) -> Box[T] {
        Box[T] { value: value }
    }

    // methods may declare their own parameters on top of the impl's
    fn map[U](self, f: fn(T) -> U) -> Box[U] {
        Box[U] { value: f(self.value) }
    }
}
```

The impl's parameters are bound by the receiver's type arguments at every call
site: `Box[Int].get` returns `Int`, `Box[Str].get` returns `Str`. A generic method
can be called with inferred arguments (`b.map(double)`) or explicit ones
(`b.map[Str](str)`); explicit method arguments use the same bracket rule as
generic calls (see [brackets.md](brackets.md)).

Concrete impls (`impl Box[Int]`) remain valid, and a generic impl must not define
the same method twice for the same concrete type. Trait implementations follow
the same rules, including generic traits and generic impl headers:

```larkin
trait Getter[T] {
    fn get(self) -> T
}

struct Box[T] { value: T }

impl Getter[T] for Box[T] {
    fn get(self) -> T { self.value }
}

trait Show {
    fn show(self) -> Str
}

impl Show for Box[Int] {
    fn show(self) -> Str { "Box(" + str(self.value) + ")" }
}
```

An `impl` block must live in the module that declares the type, otherwise it is
**E3025**. Function type parameters may carry trait bounds (section 4).

## 4. Trait bounds (0.2.5-PreRelease1)

A function's type-parameter list may constrain its parameters:

```larkin
fn print_all[T: Show](items: [T]) -> Void {
    for i in 0..len(items) { println(items[i].show()) }
}
```

Bounds may also be added in a `where` clause before the body, and combined
with `+`:

```larkin
fn format[T](x: T) -> Str where T: Show + Eq { str(x) }
```

When the function is instantiated (including via `::<...>`), the checker
substitutes the actual type arguments and verifies that an
`impl Trait for Type` block exists for every bound. A missing implementation
is **E3030**; monomorphisation and `FnSig` interfaces are otherwise unchanged.
Associated-type bounds (`U::Output: Debug`) are parsed and exported in the
interface but are not checked yet (specification clause 19.3).

Bounds are function-only: `struct S[T: Foo]` is **E1012**. Generic bodies are
still checked as written, so a bound does not make a trait method callable on
an unconstrained value — the bound is a call-site requirement, not a new
dispatch mechanism. Deliberately still absent:

* `impl Trait` in argument/return position — **E3027**;
* dynamic trait objects (`dyn Trait`) — **E3020** for trait-as-type attempts;
* generic classes and method overloading by type — **E3027**.

Traits remain statically dispatched: method calls are resolved at compile time
from the receiver's concrete type. See [language-reference.md](language-reference.md)
§27.1 and specification clauses 11 and 19.3.

## 5. Generic arity and inference

Arity is fixed by the declaration. `Pair` takes exactly two type arguments;
`identity` takes exactly one.

```larkin
let bad1: Pair[Int] = ...           // E3016
let bad2 = identity[Int, Str](1)    // E3016
```

Inference uses the argument types at the call site:

```larkin
let x = identity(42)        // T = Int
let y = identity("text")    // T = Str
let z = identity([1, 2])    // T = [Int]
```

Type arguments may also be supplied even when inference would work; an explicit
list always wins and is checked against the declaration.

## 6. Runtime representation

Because the VM tags every value dynamically:

* an `Int` and an `Int` inside a `Pair[Int, Str]` have the same representation;
* specializing a function does not change its instruction sequence — the same
  bytecode is emitted for each `mono_key`;
* arrays, tuples and structs store their element values uniformly;
* enum payloads are stored per variant and read with the variant's payload index.

Monomorphisation is therefore about **type identity and name resolution**, not
about different machine representations. The names in the `$`-encoded scheme are
the stable, observable consequence: diagnostics, `dump-ast` and stack traces show
them, and the cache stores one compiled body per instantiation.

## 7. What is cached

Which instantiations exist is determined by the call sites in the whole program,
so linking happens after all units have been checked. A unit's object stores its
generic **templates** plus the `mono_key`s its own code references. When another
unit starts using a new instantiation, the linker clones it from the defining
unit's template. This keeps the incremental cache honest: changing the private
body of `identity` recompiles `util`, while the existing specializations are
rebuilt from the new template at link time.

## 8. Summary

| Feature | Supported |
|---|---|
| generic functions `fn f[T](x: T) -> T` | yes |
| generic structs and enums | yes |
| generic traits | yes |
| explicit type arguments `f[Int](x)` | yes |
| inference from arguments | yes |
| monomorphised bytecode per instantiation | yes (`.mono_key`) |
| type parameters on `impl` blocks (`impl Box[T]`) | yes |
| generic methods (`fn map[U](...)`) | yes |
| method type arguments (`value.map[Str](...)`) | yes |
| trait bounds / `where` | yes — **E3030** for a missing impl |
| `impl Trait`, `dyn Trait` | no — **E3027** / **E3020** |
| generic function values `f::<Int>` (turbofish) | yes |
| uninstantiated generic function values (`let g = f`) | no — **E3027** |
