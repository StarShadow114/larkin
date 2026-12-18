# The Type System

Larkin is statically typed: every expression has a type known at compile time, no
implicit conversions happen, and a program that fails type checking never reaches
the bytecode compiler. The type model is small on purpose — there are no
subtyping relationships, no inheritance and no dynamic trait objects.

## 1. Types

| Type | Written as | Values |
|---|---|---|
| Integer | `Int` | signed 64-bit integers, wrapping on overflow |
| Float | `Float` | IEEE-754 double precision |
| Boolean | `Bool` | `true`, `false` |
| Character | `Char` | one Unicode code point, stored as an `Int` code point at run time |
| String | `Str` | UTF-8 text, immutable, indexed and sliced by character |
| Void | `Void` | no useful value; functions without `-> T` return `Void` |
| Array | `[T]` | growable, mutable sequence of `T` |
| Tuple | `(A, B, …)` | fixed-size product of distinct types |
| Function | `fn(A, B) -> R` | a callable value |
| Named | `Name` or `Name[Args]` | a struct, enum or trait-constrained type |
| Optional | `T?` | either a `T` or `nil` |
| Any | `Any` | a value of unknown type, accepted by a few builtins |
| Range | — (internal) | produced by `a..b`, only usable as a `for` iterable |

`Void` is not `nil`. A function with return type `Void` returns no value; a value
of type `T?` may be `nil`. Confusing the two is a type error: `nil` requires an
optional type (**E3017**).

`Char` is a distinct type, but its runtime representation is the integer code
point: `print('a')` writes `97`, not `a`. Use a one-character `Str` (`"a"`) for
textual output and `Char` for indexing, comparison and code-point arithmetic.

Type syntax:

```larkin
let n: Int = 1
let xs: [Int] = [1, 2, 3]
let grid: [[Int]] = [[1, 2], [3, 4]]
let pair: (Int, Str) = (1, "one")
let f: fn(Int) -> Int = double
let maybe: Int? = nil
let nested: [Int?]? = nil
```

Precedence in type syntax: `?` binds tighter than `[ ]`, so `[Int?]` is an array
of optionals and `[Int]?` is an optional array. `fn(...) -> T` is a type
constructor like any other.

## 2. Type inference

The checker infers types locally; there are no global type variables that leak
across function boundaries.

Inference rules, in order of application:

1. **Literals** have fixed types: `1` is `Int`, `1.5` is `Float`, `true` is
   `Bool`, `'a'` is `Char`, `"a"` is `Str`, `nil` is the optional "no value".
2. **Bindings** get the type of their initializer, or the written annotation. If
   both exist, they must agree (**E3001**).
3. **Parameters** are typed by their annotations; a function body is checked with
   those types.
4. **Calls** check arguments against the callee's parameter types and yield the
   declared return type. Generic calls infer type arguments from the argument
   types (see [generics.md](generics.md)).
5. **`if` as an expression** requires both branches, and both must have the same
   type; without `else` its type is `Void` (**E3010**).
6. **`match`** requires every arm body to have the same type (**E3011**) and its
   patterns to be exhaustive (**E3012**).
7. **Blocks** have the type of their final expression when it is not terminated
   by `;`; otherwise `Void`.
8. **`while`/`for`/`loop`** have type `Void`.

Some situations genuinely need an annotation, reported as **E3013**:

* a generic function whose type parameter appears only in its return type:
  `fn make[T]() -> T` called as `make()` cannot infer `T`;
* an empty array literal `[]` (**E3023** is the more specific code);
* `nil` without a surrounding optional context (**E3017**).

```larkin
fn make[T]() -> T {
    panic("no default value")
}

fn main() -> Void {
    let a: Int = make()     // annotation supplies T = Int
    let xs: [Int] = []      // annotation supplies the element type
}
```

## 3. No implicit numeric conversion

`Int`, `Float`, `Char` and `Bool` are **distinct** types. A value never converts
implicitly, even when the conversion would be lossless:

```larkin
let a: Float = 1        // error E3002: no implicit numeric conversion
let b: Int = 1.0        // error E3002
let c: Int = 'a'        // error E3001
```

This applies everywhere: assignment (**E3014** for reassignment, **E3001**
otherwise), arguments (**E3006**), returns (**E3015**), operands (**E3003**) and
conditions (**E3004**).

## 4. Casts

The `as` operator performs the only allowed conversions. Every cast is explicit,
and the checker rejects impossible ones with **E3022**.

| From | To | Behaviour |
|---|---|---|
| `Int` | `Float` | exact for values representable exactly; nearest `Float` otherwise |
| `Float` | `Int` | truncates toward zero; out-of-range values are undefined for the programmer (do not rely on them) |
| `Int` | `Char` | interprets the integer as a Unicode code point |
| `Char` | `Int` | the code point value |
| `Int` | `Int` | identity (useful in generic code) |
| `Float` | `Float` | identity |

```larkin
let n = 3
let f = n as Float          // 3.0
let back = f as Int         // 3
let c = 65 as Char          // 'A'
let code = 'A' as Int       // 65
```

There is **no** cast between strings and numbers, or between unrelated named
types. Use the builtin functions for text/number conversion: `str(value)` renders
a value as text, and `int(value)` converts a `Float`, `Char` or `Int` to `Int`.

## 5. Optionals

`T?` means "a `T`, or `nil`". Optionals force you to handle absence explicitly:

```larkin
fn find(names: [Str], target: Str) -> Int? {
    for i in 0..len(names) {
        if names[i] == target {
            return i
        }
    }
    return nil
}

fn main() -> Void {
    let index = find(["a", "b"], "b")
    let text = match index {
        nil => "not found",
        i => "found at " + str(i),
    }
    println(text)
}
```

Rules:

* `nil` only has an optional type (**E3017**).
* `expr!` unwraps an optional, producing the inner type. If the value is `nil`, the
  program fails at runtime with **R0001** and a stack trace. Unwrapping a
  non-optional is **E3018**.
* `match` with a `nil` pattern is the safe way to handle absence; a match over an
  optional is exhaustive only if it covers `nil` or has a wildcard (**E3012**).
* An optional is not coerced to its inner type. `let x: Int = maybe` is
  **E3001**; write `maybe!` or match.

There is no `?` postfix operator in expression position: only the type suffix
`T?`. Optional chaining does not exist; unwrap or match.

## 6. Equality and comparison

Equality (`==`, `!=`) is **structural** and works for `Int`, `Float`, `Char`,
`Bool`, `Str`, arrays, tuples, structs and enums:

```larkin
println(str([1, 2] == [1, 2]))          // true
println(str((1, "a") == (1, "a")))      // true
println(str(Point { x: 1, y: 2 } == Point { x: 1, y: 2 }))   // true
```

* Arrays compare element by element, including length.
* Structs compare field by field.
* Enums compare the variant tag and, when the variant carries a payload, the
  payload values.
* `nil == nil` is `true`; an optional compared with `nil` is `false` when it holds
  a value.
* `Float` equality is IEEE equality: `NaN != NaN`.

Ordering (`<`, `<=`, `>`, `>=`) is defined for `Int`, `Float`, `Char`, `Str` and
arrays/tuples of orderable elements, comparing lexicographically. Booleans are
not ordered; use `==`/`!=`.

## 7. `Any`

`Any` is the top type used by the printing builtins (`print`, `println`,
`eprintln`, `str`). A value of any type can be passed where `Any` is expected.
Beyond passing and printing, operations on `Any` are rejected with **E3003**,
because the dynamic type is unknown at compile time:

```larkin
fn show(value: Any) -> Void {
    println(str(value))     // fine
}
```

`Any` exists so that a single print family and a few builtins can accept every
value; it is not a dynamic typing escape hatch. Prefer concrete types in your own
code.

## 8. Functions as types

A function type is written `fn(Params) -> Ret`. Named functions can be used as
values and stored in variables, arrays or fields:

```larkin
fn double(n: Int) -> Int { n * 2 }
fn triple(n: Int) -> Int { n * 3 }

fn apply(f: fn(Int) -> Int, value: Int) -> Int {
    f(value)
}

fn main() -> Void {
    println(str(apply(double, 10)))   // 20
}
```

Function values are compared by identity, not structurally. Parameters are
**contravariant** and return types are **covariant**: a function that accepts
`Any` (such as the builtin `str`) can be passed where `fn(Int) -> Str` is
expected. Functions must still agree on arity. A function value either names an existing
function or is an anonymous function (`fn(x: Int) -> Int { x + 1 }`) that captures
local state by value; an uninstantiated generic function value is still **E3027**,
while `f::<Int>` explicitly instantiates one.

## 9. Mutability and the type system

Borrow rules are checked statically on top of these mutability rules: `&mut x` requires a `mut` binding (E4005), active borrows restrict further uses (E4001–E4003), and `move x` transfers ownership of a binding (E4006). Lifetimes come from block scopes (E4004); see section 25 of [language-reference.md](language-reference.md).

Mutability is a property of a **binding**, not of a type:

```larkin
let count = 0            // immutable binding
let mut total = 0        // mutable binding
total = total + 1        // ok
```

* Assigning to an immutable binding is **E2005**.
* Reassigning a mutable binding with a different type is **E3014**.
* Array elements and struct fields may be assigned through a mutable binding.
* `push` requires a mutable array binding.

A type never "becomes" mutable; `[Int]` is the same type either way, and passing
an array to a function cannot change the callee's ability to mutate the argument's
binding.

## 10. Summary of type errors

| Code | Meaning |
|---|---|
| E3001 | general type mismatch |
| E3002 | no implicit numeric conversion |
| E3003 | operator not defined for these types |
| E3004 | condition is not `Bool` |
| E3005 | wrong argument count |
| E3006 | argument type mismatch |
| E3007 | value is not callable |
| E3008 | value is not indexable |
| E3009 | index is not `Int` |
| E3010 | `if` branch types differ |
| E3011 | match arm types differ |
| E3012 | non-exhaustive match |
| E3013 | type annotation required |
| E3014 | reassignment type mismatch |
| E3015 | return type mismatch |
| E3016 | generic arity mismatch |
| E3017 | `nil` needs an optional type |
| E3018 | unwrap of a non-optional |
| E3020 | trait used as a type |
| E3021 | value used where a struct is required |
| E3022 | invalid cast |
| E3023 | empty array literal needs an annotation |
| E3024 | pattern does not match the subject type |
| E3026 | a path can return without a value |
| E3027 | unsupported feature |

See [error-codes.md](error-codes.md) for a snippet for every code.


## 11. Type subcategories

A subcategory names a specialization of a type without changing its runtime
representation. Built-in subcategories exist for the primitives:

```larkin
let signed: Int::Signed = 1 as Int::Signed
let unsigned: Int::Unsigned = 2 as Int::Unsigned
let finite: Float::Finite = 1.5 as Float::Finite
let utf8: Str::Utf8 = "text" as Str::Utf8
```

Rules:

* `T::S` is assignable to `T` (upcast, implicit); `T` is **not** implicitly
  assignable to `T::S` (downcast needs `as`, otherwise **E0711**).
* Two sibling subcategories (`Int::Signed` and `Int::Unsigned`) are not
  implicitly interchangeable; convert through `Int`.
* Subcategories may nest (`Int::Signed::Positive`). Nested paths upcast to any
  declared prefix; a deeper downcast is an explicit `as`.
* `Int::Signed` and `Int` are interchangeable in arithmetic, comparisons and
  calls: the operation yields the base type. Subcategories never change memory
  layout or runtime values.
* Subcategories participate in monomorphisation: `identity[Int::Signed](x)` and
  `identity[Int](x)` are two distinct instantiations.

Custom subcategories are declared by an `impl` block for the subcategory path
in the type's own module:

```larkin
struct Foo { value: Int }

impl Foo::Bar {
    fn bar(self) -> Int { self.value + 1 }
}

fn main() -> Void {
    let base = Foo { value: 1 }
    let bar = base as Foo::Bar
    println(str(bar.value))   // fields and base methods still work
    println(str(bar.bar()))   // methods of the subcategory
}
```

Using a custom subcategory without its `impl` declaration is **E0710**;
non-exported type subcategories are private like other declarations.
