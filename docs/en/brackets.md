# Brackets: Arrays, Indexing, Slices and Generics

`[` has three different meanings in Larkin, and one of them can be mistaken for a
fourth (type arguments). This chapter states the exact disambiguation algorithm
and works through boundary cases. The short rule:

* at the **start of an expression**, `[` begins an **array literal**;
* after a **primary expression**, `[` is **indexing or slicing**;
* after a **path/identifier**, `[` may instead introduce **generic type
  arguments**, decided by speculative parsing;
* in **type position**, `[T]` is the array type (a separate grammar rule, no
  ambiguity).

## 1. The three meanings

### 1.1 Array literal — expression position

When an expression is expected, `[` starts an array literal:

```larkin
let empty: [Int] = []
let numbers = [10, 20, 30]
let words = ["a", "b"]
let nested = [[1, 2], [3, 4]]
```

The element type is the common type of the elements. An empty literal has no
element to infer from, so the binding must be annotated (**E3023**). Arrays are
mutable sequences; `len(a)` gives the length and `a[i]` reads or writes an
element.

### 1.2 Indexing — postfix `[expr]`

Immediately after a primary expression, `[` starts postfix indexing. The index
must be an `Int` (**E3009**):

```larkin
let numbers = [10, 20, 30]
let first = numbers[0]      // 10
numbers[1] = 99             // requires a mutable binding
```

`Str` indexing yields a `Char`; array indexing yields the element type; tuple
indexing requires a constant index.

### 1.3 Slicing — postfix `[start..end]`

A slice is written with `..`. Slice ranges are **half-open**: `a[1..3]` contains
elements at indices 1 and 2, not 3.

```larkin
let numbers = [10, 20, 30, 40]
let middle = numbers[1..3]    // [20, 30]
let tail = numbers[2..]       // [30, 40]
let head = numbers[..2]       // [10, 20]
let copy = numbers[..]        // copy of the whole array
let text = "hello"[1..3]      // "el"
```

Slicing an array copies it; slicing a `Str` yields a new `Str`; slicing a tuple is
not supported. Bounds must satisfy `0 <= start <= end <= len`, otherwise the
program fails at runtime with **R0007**. Both sides are optional, but at least one
side must be present (`a[..]` is the whole range).

### 1.4 Type position — `[T]`

Inside a type annotation, `[T]` is the array type and there is no speculation:

```larkin
let xs: [Int] = [1, 2]
let optional_array: [Int]? = nil
let array_of_optionals: [Int?] = [nil, 1]
```

## 2. The disambiguation algorithm

The only genuinely ambiguous case is `Ident[` in expression position. The parser
resolves it exactly as follows:

1. Save the token position.
2. **Speculatively** parse the tokens after `[` as a comma-separated list of
   **types**, followed by `]`.
   * If that fails at any point (an expression operator, an invalid type token, a
     missing `]`, …), roll back to the saved position and parse the `[` as
     **indexing or slicing**.
3. If the type list parsed and the matching `]` is followed by one of:
   * `(` — a **generic call**, e.g. `identity[Int](x)`;
   * `{` — a **generic struct literal**, e.g. `Pair[Int, Str] { … }`;
   * `::` — a qualified path continuing after type arguments, e.g. an associated
     item of a generic type;
   then commit to **generic application**.
4. Otherwise — `]` is followed by anything else (a newline, `;`, `)`, `]`, `,`,
   an operator, …) — roll back and parse **indexing or slicing**.

The commit tokens are the entire decision. This gives a deterministic, locally
decidable rule with no backtracking beyond the speculative type list.

## 3. Boundary cases

Each case below shows the source, the decision and the expected result.

### Case 1 — array literal at the start of an expression

```larkin
let xs = [1, 2, 3]
```

**Why:** `[` is in expression position, not after a primary expression.
**Result:** `[Int]` with elements 1, 2, 3.

### Case 2 — plain indexing

```larkin
let xs = [1, 2, 3]
let x = xs[1]
```

**Why:** `xs` is a primary expression, `[` follows it, the token after `]` is a
newline, which does **not** commit to generic application. Speculation parses `1`
as an invalid type anyway, so it rolls back immediately.
**Result:** `Int`, value `2`.

### Case 3 — half-open slice

```larkin
let xs = [10, 20, 30, 40]
let part = xs[1..3]
```

**Why:** after `]` comes a newline → not generic; the type-list speculation fails
at `..`, so indexing/slicing is parsed. `..` inside `[` means slice.
**Result:** `[20, 30]`; `xs` is unchanged (slicing copies).

### Case 4 — open-ended slice

```larkin
let xs = [10, 20, 30, 40]
let tail = xs[2..]
let head = xs[..2]
```

**Why:** same as case 3; one side of the range is omitted.
**Result:** `tail == [30, 40]`, `head == [10, 20]`.

### Case 5 — slice bounds are expressions

```larkin
let xs = [10, 20, 30, 40]
let i = 1
let j = 3
let part = xs[i..j]
let copy = xs[i + 1..j]
```

**Why:** type-list speculation sees identifier `i` (a valid type name), then the
next token is `..`, not `,` or `]`, so speculation fails and the parser rolls back
to slice parsing.
**Result:** `part == [20, 30]`, `copy == [30]`.

### Case 6 — index expression with an operator

```larkin
let xs = [10, 20, 30]
let i = 1
let x = xs[i + 1]
```

**Why:** speculation parses the type `i`, then expects `,` or `]` but finds `+` →
speculation fails → postfix indexing parses the full expression `i + 1`.
**Result:** `Int`, value `30`.

### Case 7 — generic call

```larkin
fn identity[T](value: T) -> T { value }
let n = identity[Int](41)
```

**Why:** speculation parses `Int` as a type and then `]`; the next token is `(`,
which commits to generic application.
**Result:** call to `identity$Int`, value `41`.

### Case 8 — generic call with two type arguments

```larkin
fn pair[A, B](a: A, b: B) -> (A, B) { (a, b) }
let p = pair[Int, Str](1, "one")
```

**Why:** the speculative list parses `Int, Str`, then `]` followed by `(` commits.
**Result:** `(Int, Str)` = `(1, "one")`.

### Case 9 — generic struct literal

```larkin
struct Pair[A, B] {
    first: A,
    second: B,
}
let p = Pair[Int, Str] { first: 1, second: "one" }
```

**Why:** `]` is followed by `{`, which commits to a generic struct literal.
**Result:** a `Pair[Int, Str]` value.

### Case 10 — qualified generic path

```larkin
let n = util::identity[Int](41)
```

**Why:** the primary is a qualified path; the speculative type list is `Int` and
`]` is followed by `(` → generic application on the qualified function.
**Result:** call to `util::identity$Int`.

### Case 11 — chained indexing

```larkin
let matrix = [[1, 2], [3, 4]]
let cell = matrix[0][1]
```

**Why:** the first `[` is postfix on `matrix`; after its `]` comes another `[`,
which is not a commit token, so it is indexing. The second `[` is postfix on
`matrix[0]`.
**Result:** `Int`, value `2`.

### Case 12 — index then field access

```larkin
struct Point { x: Int, y: Int }
let points = [Point { x: 1, y: 2 }]
let x = points[0].x
```

**Why:** after `]` comes `.`, not a commit token → indexing; then `.x` is a field
access on the element.
**Result:** `Int`, value `1`.

### Case 13 — the ambiguity the commit rule creates: array of functions

```larkin
fn twice(n: Int) -> Int { n * 2 }
let fns: [fn(Int) -> Int] = [twice]
let result = fns[0](3)
```

**Why:** `fns[0]` is followed by `(`. The speculative type list parses `0`? No —
`0` is a numeric literal and not a valid type, so speculation fails and indexing
wins. The result is `([fn(Int) -> Int])[0]` called with `3`.
**Result:** `6`.

Now make the subscript a *name* that could also be a type:

```larkin
fn twice(n: Int) -> Int { n * 2 }
let fns = [twice]
let i = 0
let result = fns[i](3)
```

**Why:** `fns[i]` is followed by `(` and `i` parses as a type name — so the parser
commits to the generic call `fns[i](3)`, which then fails to type-check because
`fns` is not generic. This is a direct consequence of the documented rule.
**Result:** a type error. **Workaround:** bind the element first:

```larkin
let selected = fns[i]
let result = selected(3)
```

### Case 14 — indexing inside a condition

```larkin
let flags = [true, false]
if flags[0] {
    println("set")
}
```

**Why:** in the head expression of `if`, `while` or `for`, a following `{` opens
the loop/conditional body and can never be a struct literal. The parser therefore
discards the speculative generic parse in that position and treats `flags[0]` as
indexing. No parentheses are needed; the parenthesised form is equally valid and
sometimes clearer:

```larkin
if (flags[0]) {
    println("set")
}
```

**Why the parenthesised form works:** after `]` comes `)`, not a commit token, so
`flags[0]` is parsed as indexing, and the outer `(...)` is the condition.
**Result:** prints `set`.

### Case 15 — element assignment through indexing

```larkin
let mut xs = [1, 2, 3]
xs[1] = 5
```

**Why:** `xs[1]` is postfix indexing; assignment target is an array element, which
requires the binding to be mutable.
**Result:** `xs == [1, 5, 3]`.

### Case 16 — empty array literal needs an annotation

```larkin
let xs = []
```

**Why:** `[` in expression position is an array literal, but with no elements its
element type cannot be inferred.
**Result:** **E3023**; fix with `let xs: [Int] = []`.

### Case 17 — string index and slice

```larkin
let text = "hello"
let first = text[0]        // 'h', a Char
let middle = text[1..3]    // "el", a Str
```

**Why:** postfix `[` on a `Str` value; `]` followed by newline → index/slice.
**Result:** `first` is a `Char`; `middle` is a `Str`.

### Case 18 — generic method type arguments

```larkin
struct Box[T] { value: T }

impl Box[T] {
    fn map[U](self, f: fn(T) -> U) -> Box[U] { ... }
}

let b = Box[Int] { value: 5 }
let c = b.map[Str](str)
```

**Why:** after the method name `map`, the bracket list parses as types and the
closing `]` is followed by `(` → generic application for the method call.
**Result:** `c` is a `Box[Str]`; with `b.map(str)` the type argument is inferred.

## 4. Rules of thumb

* To use a generic function as a **value**, write `f::<Int>` (turbofish); a standalone `f[Int]` stays an index expression, because `[` commits to generic application only when followed by `(`, `{` or `::` (section 24 of [language-reference.md](language-reference.md)).

* If you want an **array literal**, put `[` where a value is expected.
* If you want an **index or slice**, write it directly after the value. If the
  bracket is followed by `(`, `{` or `::`, parenthesise the index expression or
  bind it to a local first.
* If you want **type arguments**, the declaration supplies the parameters and the
  call site `]` must be followed by `(`, `{` or `::`. If it is not, the parser
  treats the brackets as indexing — add parentheses or reorder the expression.
* Method type arguments (`value.method[Type](...)`) follow the same commit rule:
  the `]` must be followed by `(`.
* In a condition (`if`, `while`, `for`), a `{` after the bracket opens the body
  and is never a struct literal, so `if flags[0] { … }` is parsed as indexing;
  parentheses are optional there. In other expression positions `]` followed by
  `{` still commits to a generic struct literal.

## 5. Related diagnostics

| Code | Meaning in the bracket context |
|---|---|
| E1007 | `[` never closed |
| E1008 | wrong closing delimiter, e.g. `[1, 2)` |
| E3016 | wrong number of generic type arguments |
| E3013 | type arguments could not be inferred |
| E3023 | empty array literal without annotation |
| E3009 | index is not `Int` |
| E3008 | value is not indexable |
| R0002 | index outside `0..len` |
| R0007 | slice bounds invalid |

Slice ranges are **half-open** while match range patterns are **inclusive**; the
difference is deliberate and is explained in
[language-reference.md](language-reference.md#8-patterns-and-match).
