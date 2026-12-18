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
**E3025**. Trait bounds on type parameters are still not supported (section 4).

## 4. No trait bounds — explicitly not implemented

Larkin has **no trait bounds**. You cannot write:

```larkin
fn print_all[T: Show](items: [T]) -> Void {   // error E3027
    for i in 0..len(items) {
        println(items[i].show())
    }
}
```

and there is no `where` clause. Generic bodies are checked as written, so a
generic function may only use operations that are valid for **every** `T` — which
in practice means passing values around, storing them in structures, comparing
them structurally, and calling non-generic functions that accept them. To call a
trait method on a generic value you must know its concrete type; the usual
workaround in Larkin's subset is to write a small non-generic wrapper function
for each concrete type, or to take the concrete type directly.

This is a deliberate limitation of the implemented subset, not an oversight:

* no bounds (`[T: Show]`) — **E3027**;
* no `where` clauses — **E3027**;
* no `impl Trait` in argument/return position — **E3027**;
* no dynamic dispatch on a type parameter — **E3020** for trait-as-type attempts.

Dynamic trait objects (`dyn Trait`) do not exist either. Traits are always
statically dispatched: a method call is resolved from the receiver's concrete
type at compile time.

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
| trait bounds / `where` | no — **E3027** |
| `impl Trait`, `dyn Trait` | no — **E3027** / **E3020** |
| generic function values `f::<Int>` (turbofish) | yes |
| uninstantiated generic function values (`let g = f`) | no — **E3027** |
