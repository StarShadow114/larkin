# Language Reference

This chapter describes the implemented Larkin language: lexical structure,
grammar, operators, statements, declarations and patterns. It is a reference, not
a tutorial; runnable introductions live in
[getting-started.md](getting-started.md).

## 1. Lexical structure

### 1.1 Source files

Source files are UTF-8 text with the `.lk` extension. Line endings may be `\n`,
`\r\n` or a lone `\r`. Spans and diagnostics are 1-based (line and column), and
tabs are displayed as four spaces in diagnostics while counting as one character
internally.

### 1.2 Identifiers

```text
identifier = ( letter | "_" ) { letter | digit | "_" }
letter     = "A"…"Z" | "a"…"z"
digit      = "0"…"9"
```

Identifiers are **ASCII only**. A non-ASCII letter looks like an identifier but is
rejected with **E0009**, so programs cannot become visually ambiguous. User-facing
text belongs in string literals.

### 1.3 Keywords

Reserved lower-case keywords:

```text
fn  let  mut  if  else  while  for  in  return  break  continue
struct  enum  impl  trait  match  import  export  as  from
true  false  nil
```

Reserved type keywords (capitalised, case-sensitive):

```text
Int  Float  Bool  Char  Str  Void  Any
```

Keywords cannot be used as identifiers (**E1015**).

### 1.4 Integer literals

```larkin
let decimal = 42
let separated = 1_000_000
let hex = 0xDEAD_BEEF
let binary = 0b1010_0001
```

Digit separators must be between digits (`1_000` ok, `1__0`, `_1` and `1_`
rejected, **E0005**). `Int` is signed 64-bit; a literal above `2^63 - 1` is
**E0007**.

### 1.5 Float literals

```larkin
let a = 3.14
let b = 1.0
let c = 2e10
let d = 1.5e-3
```

A float literal needs digits on both sides of the point (`1.` is not a float
literal) or an exponent.

### 1.6 String literals

```larkin
let simple = "hello"
let escapes = "line1\nline2\ttabbed"
let unicode = "\u{1F600}"
let raw = r"C:\temp\no\escapes"
let multiline = """first line
second line"""
let raw_multiline = r"""back\slash stays"""
```

Escape sequences: `\n`, `\t`, `\r`, `\0`, `\\`, `\'`, `\"`, and `\u{…}` with one
to six hexadecimal digits. Anything else is **E0003**; a malformed `\u{…}` is
**E0008**; a string not closed before the end of the line is **E0002**. Raw
strings (`r"…"`) do not process escapes.

### 1.7 Character literals

```larkin
let a = 'a'
let newline = '\n'
let emoji = '\u{1F600}'
```

A character literal must contain exactly one character (escapes count as one).
Empty (`''`), multi-character (`'ab'`) and line-crossing literals are **E0004**.

**Printing a `Char`:** at run time a `Char` is stored as its integer Unicode code
point, and the printing builtins render that numeric value. `print('a')` therefore
writes `97`, not `a`. To print the glyph, use a one-character string such as
`"a"`. `Char` is intended for indexing, comparisons and code-point conversion;
human-readable text should be `Str`.

### 1.8 Boolean and nil literals

```larkin
let yes = true
let no = false
let absent: Int? = nil
```

`nil` is not a value of any non-optional type (**E3017**).

### 1.9 Comments

```larkin
// line comment
/// documentation comment attached to the next declaration
/* block comment */
/* nested /* block comments */ are supported */
```

An unterminated block comment is **E0006**. Documentation comments (`///`) are
attached to the following declaration and are available to tooling.

### 1.10 Operators and punctuation

```text
...  **  ==  !=  <=  >=  &&  ||  ->  =>  ::  ..
+=  -=  *=  /=  %=  <<  >>  +  -  *  /  %  !  =  &  |  ^  ~  <  >
(  )  [  ]  {  }  :  ;  ,  @  #  .  ?
```

`!` is both prefix logical NOT and postfix optional unwrap; context decides.
`&`, `*`, `~` are only valid in the positions described below — prefix `&` and
`*` (reference-like operators) are **not implemented** and are rejected with
**E3027**.

## 2. Program grammar (EBNF)

```ebnf
program        = { declaration } EOF ;

declaration    = { attribute } { directive } core_decl ;
core_decl      = import_decl
               | [ "export" ] fn_decl
               | [ "export" ] struct_decl
               | [ "export" ] enum_decl
               | [ "export" ] trait_decl
               | impl_decl ;

attribute      = "@" IDENT [ "(" [ expr { "," expr } ] ")" ] ;
directive      = "#" IDENT "(" [ IDENT ":" expr { "," IDENT ":" expr } ] ")" ;

import_decl    = "import" path [ "as" IDENT ]
               | "import" "{" import_name { "," import_name } "}" "from" path ;
import_name    = IDENT [ "as" IDENT ] ;
path           = IDENT { "::" IDENT } ;

fn_decl        = "fn" IDENT [ "[" IDENT { "," IDENT } "]" ]
                 "(" [ param { "," param } ] ")" [ "->" type ]
                 [ block ] ;
param          = "self" | IDENT ":" type ;

struct_decl    = "struct" IDENT [ "[" IDENT { "," IDENT } "]" ]
                 "{" [ field { "," field } [ "," ] ] "}" ;
field          = IDENT ":" type ;

enum_decl      = "enum" IDENT [ "[" IDENT { "," IDENT } "]" ]
                 "{" [ variant { "," variant } [ "," ] ] "}" ;
variant        = IDENT [ "(" [ type { "," type } ] ")" ] ;

trait_decl     = "trait" IDENT [ "[" IDENT { "," IDENT } "]" ]
                 "{" { fn_sig } "}" ;
fn_sig         = "fn" IDENT "(" [ param { "," param } ] ")" [ "->" type ] ;

impl_decl      = "impl" [ type "for" ] type "{" { fn_decl } "}" ;

type           = "[" type "]"
               | "(" type { "," type } ")"
               | "fn" "(" [ type { "," type } ] ")" [ "->" type ]
               | path [ "[" type { "," type } "]" ]
               | type "?" ;

block          = "{" { newline } { statement } "}" ;
statement      = let_stmt | expr [ ";" ] ;
let_stmt       = "let" [ "mut" ] IDENT [ ":" type ] [ "=" expr ] ;

expr           = assign ;
assign         = range [ ( "=" | "+=" | "-=" | "*=" | "/=" | "%=" ) assign ] ;
range          = logic_or [ ".." logic_or ] ;
logic_or       = logic_and { "||" logic_and } ;
logic_and      = equality { "&&" equality } ;
equality       = relational { ( "==" | "!=" ) relational } ;
relational     = bit_or { ( "<" | "<=" | ">" | ">=" ) bit_or } ;
bit_or         = bit_xor { "|" bit_xor } ;
bit_xor        = bit_and { "^" bit_and } ;
bit_and        = shift { "&" shift } ;
shift          = additive { ( "<<" | ">>" ) additive } ;
additive       = multiplicative { ( "+" | "-" ) multiplicative } ;
multiplicative = cast { ( "*" | "/" | "%" ) cast } ;
cast           = unary [ "as" type ] ;
unary          = ( "-" | "!" | "~" ) unary | power ;
power          = postfix [ "**" unary ] ;
postfix        = primary { call | index_or_slice | "." IDENT | "!" } ;
call           = "(" [ expr { "," expr } ] ")" ;
index_or_slice = "[" [ expr ] [ ".." [ expr ] ] "]" ;

primary        = literal | IDENT | path | "(" expr ")"
               | "(" expr "," expr { "," expr } ")"
               | "[" [ expr { "," expr } ] "]"
               | if_expr | while_expr | for_expr | loop_expr
               | match_expr | block ;

if_expr        = "if" expr block [ "else" ( if_expr | block ) ] ;
while_expr     = "while" expr block ;
for_expr       = "for" IDENT "in" range block ;
loop_expr      = "loop" block ;
match_expr     = "match" expr "{" match_arm { "," match_arm } [ "," ] "}" ;
match_arm      = pattern [ "if" expr ] "=>" expr ;

pattern        = "_" | IDENT | literal
               | pattern ".." pattern
               | variant_pattern | tuple_pattern | "nil" ;
tuple_pattern  = "(" pattern { "," pattern } ")" ;
variant_pattern= [ IDENT "::" ] IDENT [ "(" [ pattern { "," pattern } ] ")" ] ;
```

Notes on this grammar:

* A `return` expression is `return [expr]`; `break` and `continue` take no
  argument.
* `range` is the grammar position used by `for` and by slice brackets; a range
  produces the internal `Range` value and is only valid as a `for` iterable.
* The type grammar's `?` is postfix and binds tighter than `[ ]`.
* Generic arguments on a call are written in the same brackets as indexing; the
  commit rule in [brackets.md](brackets.md) decides.

## 3. Statements and the semicolon rule

Larkin uses **newline-terminated statements with optional semicolons**:

* A newline ends a statement. `;` at the end of a line is allowed and optional.
* Two statements on one line **must** be separated by `;`, otherwise **E1009**.
* Newlines are **suppressed inside `(` and `[`**, so call arguments and array
  literals can span lines.
* Newlines are **significant inside `{ }`**: blocks are made of lines.

Legal, and equivalent:

```larkin
let a = 1
let b = 2

let a = 1;
let b = 2;
```

Illegal — two statements, no separator (**E1009**):

```larkin
let a = 1 let b = 2
```

Legal — two statements on one line with `;`:

```larkin
let a = 1; let b = 2
```

Legal — a call split across lines, because newlines inside `()` are ignored:

```larkin
let total = add(
    1,
    2,
)
```

Legal — a block, where each line is a statement:

```larkin
fn main() -> Void {
    let a = 1
    let b = 2
    println(str(a + b))
}
```

A statement-position expression discards its value; `;` is a no-op there:

```larkin
fn main() -> Void {
    compute();     // value discarded, semicolon optional
    compute()      // value discarded too: main returns Void
}
```

### Block values

If the final item of a block is an expression **not** terminated by `;`, it
becomes the block's value:

```larkin
fn max(a: Int, b: Int) -> Int {
    if a > b { a } else { b }        // the if is the block's final expression
}

fn answer() -> Int {
    42                               // no semicolon: the block yields 42
}
```

Adding `;` makes the block yield `Void`, so a value-returning function would
fail with **E3026**:

```larkin
fn answer() -> Int {
    42;                              // error E3026: no value returned
}
```

## 4. Expressions

### 4.1 Operator precedence

Highest binding first; each row is left-associative unless noted.

| Level | Operators | Notes |
|---|---|---|
| 1 | `f(x)`, `a[i]`, `a[1..2]`, `x.field`, `x!` | postfix, left to right |
| 2 | `-x`, `!x`, `~x` | prefix, right-associative |
| 3 | `x as T` | cast |
| 4 | `**` | right-associative |
| 5 | `*` `/` `%` | |
| 6 | `+` `-` | |
| 7 | `<<` `>>` | |
| 8 | `&` | bitwise and |
| 9 | `^` | bitwise xor |
| 10 | `\|` | bitwise or |
| 11 | `<` `<=` `>` `>=` | |
| 12 | `==` `!=` | |
| 13 | `&&` | short-circuit |
| 14 | `\|\|` | short-circuit |
| 15 | `a..b` | range, used by `for` and slices |
| 16 | `=`, `+=`, `-=`, `*=`, `/=`, `%=` | assignment, right-associative, statement level |

`&&` and `||` short-circuit: the right operand is not evaluated when the result is
already known.

### 4.2 Arithmetic

```larkin
let sum = 1 + 2 * 3            // 7
let power = 2 ** 3 ** 2        // 512 (right-associative)
let rem = 7 % 3                // 1
let neg = -5
```

* `Int` arithmetic is 64-bit two's-complement and **wraps** on overflow.
* Integer division truncates toward zero; `%` has the sign of the dividend.
* `Float` arithmetic follows IEEE-754; division by zero yields infinity, not an
  error.
* `Int` division/remainder by zero is the runtime error **R0003**.
* `+` on two `Str` values concatenates.
* Other combinations are **E3003**; `Int`/`Float` never mix implicitly
  (**E3002**).

### 4.3 Comparison and equality

```larkin
let a = 1 < 2                  // true
let b = "a" < "b"              // true (lexicographic)
let c = [1, 2] == [1, 2]       // true (structural)
let d = 1.0 == 1               // error E3002: Int vs Float
```

Equality is structural for arrays, tuples, structs, enums and `Str`. Ordering is
defined for `Int`, `Float`, `Char`, `Str` and arrays/tuples of orderable values.
`nil` may only be compared with optionals.

### 4.4 Boolean and bitwise operators

```larkin
let both = true && false
let either = true || false
let not_true = !true
let mask = 0b1010 & 0b1100     // bitwise AND
let flags = 0b1010 | 0b0101    // bitwise OR
let flipped = 0b1010 ^ 0b1111  // bitwise XOR
let shifted = 1 << 4           // 16
let complement = ~0            // -1
```

Bitwise operators require `Int`. Shift counts are masked to `0..63`.
`&&`, `||` and `!` require `Bool`.

### 4.5 Casts

```larkin
let f = 3 as Float
let n = 3.9 as Int              // 3, truncates
let c = 66 as Char              // 'B'
let code = 'B' as Int           // 66
```

See [type-system.md](type-system.md#4-casts) for the complete conversion table.
Invalid casts are **E3022**.

### 4.6 Optionals and unwrap

```larkin
let maybe: Int? = 1
let value = maybe!             // Int, runtime R0001 if nil
```

`!` is postfix and binds tighter than `as`; unwrapping a non-optional is
**E3018**.

### 4.7 Arrays, tuples and indexing

```larkin
let xs = [1, 2, 3]
let pair = (1, "one")
let first = xs[0]
let second = pair.1             // tuple element access by index
```

Tuples are indexed with `.0`, `.1`, … (constant indices). Array/tuple/string
index out of bounds is **R0002** at runtime. Slicing is described in
[brackets.md](brackets.md).

### 4.8 Function values

```larkin
fn double(n: Int) -> Int { n * 2 }

fn apply(f: fn(Int) -> Int, v: Int) -> Int { f(v) }

fn main() -> Void {
    println(str(apply(double, 21)))
}
```

Named functions can be used as values; there are no lambdas or closures.

## 5. `let` bindings

```larkin
let x = 1
let mut counter = 0
let typed: Float = 1.0
let maybe: Int? = nil
let empty: [Int] = []
```

* `let` bindings are immutable; `let mut` makes the binding assignable.
* The binding's type is the annotation, or the initializer's type.
* An immutable binding assigned later is **E2005**; an unnecessary `mut` is
  **W0004**.
* Pattern bindings inside `match` are always immutable; `mut` is only for
  `let`-bound locals.
* Re-declaring a visible name shadows it and produces **W0005**.

## 6. Control flow

### 6.1 `if` / `else if` / `else`

```larkin
fn classify(n: Int) -> Str {
    if n < 0 {
        "negative"
    } else if n == 0 {
        "zero"
    } else {
        "positive"
    }
}
```

The condition must be `Bool` (**E3004**). As a statement, `if` needs no `else`. As
an expression it needs both branches to have the same type (**E3010**).

### 6.2 `while`

```larkin
fn countdown(start: Int) -> Void {
    let mut n = start
    while n > 0 {
        println(str(n))
        n = n - 1
    }
}
```

### 6.3 `loop`

```larkin
fn first_power_above(limit: Int) -> Int {
    let mut value = 1
    loop {
        if value > limit {
            return value
        }
        value = value * 2
    }
}
```

`loop` repeats forever until `break`/`return` leaves it.

### 6.4 `for`

`for` iterates arrays, `Str` (yielding `Char`) and ranges:

```larkin
fn main() -> Void {
    for i in 0..5 {                 // 0,1,2,3,4 — half-open
        println(str(i))
    }
    for ch in "hi" {
        println(str(ch))
    }
    let xs = [10, 20]
    for x in xs {
        println(str(x))
    }
}
```

Ranges used by `for` are half-open: `0..5` yields `0,1,2,3,4`. The internal range
type is only valid as a `for` iterable. The loop variable is an immutable binding
local to the loop body.

### 6.5 `break` and `continue`

```larkin
fn main() -> Void {
    for i in 0..10 {
        if i == 3 { continue }
        if i == 6 { break }
        println(str(i))
    }
}
```

Both apply to the innermost loop. Using them outside a loop is **E2006** /
**E2007**.

### 6.6 `return`

```larkin
fn sign(n: Int) -> Int {
    if n < 0 {
        return -1
    }
    if n > 0 {
        return 1
    }
    0
}
```

Returning a value from a `Void` function is a type error; missing a return value in
a non-`Void` function is **E3026**; a wrong type is **E3015**. `return` outside a
function is **E2008**.

## 7. Declarations

### 7.1 Functions

```larkin
fn add(a: Int, b: Int) -> Int {
    a + b
}

fn greet() -> Void {
    println("hi")
}

export fn public_api() -> Int { 1 }
```

Parameter types are required; `self` is only for methods and has no annotation.
The return type is optional and defaults to `Void`. A function body may only be
omitted for a trait method signature (**E1011** otherwise).

### 7.2 Structs

```larkin
struct Point {
    x: Int,
    y: Int,
}

struct Pair[A, B] {
    first: A,
    second: B,
}

let p = Point { x: 1, y: 2 }
let q: Point = Point { y: 2, x: 1 }    // field order does not matter
```

Notes:

* Fields are separated by commas; a trailing comma is allowed.
* Every field must be initialised (**E2010**); duplicate initialisers are
  **E2011**.
* Struct literals use the name followed by `{ field: value }`; for a generic type
  the arguments come first: `Pair[Int, Str] { … }`.
* Field access is `p.x`; unknown fields are **E2009**.

### 7.3 Enums

```larkin
enum Color {
    Red,
    Green,
    Blue,
}

enum Shape {
    Dot,
    Circle(Int),
    Rect(Int, Int),
}

let c = Color::Red
let s = Shape::Circle(3)
```

Variants may carry zero or more payload values. Construction uses
`Enum::Variant(payload…)`; matching uses the variant name (optionally qualified):

```larkin
fn area(shape: Shape) -> Int {
    match shape {
        Shape::Dot => 0,
        Shape::Circle(r) => 3 * r * r,
        Shape::Rect(w, h) => w * h,
    }
}
```

Unknown variants are **E2012**.

### 7.4 Traits and impls

```larkin
trait Shape {
    fn area(self) -> Int
    fn name(self) -> Str
}

struct Square {
    side: Int,
}

impl Shape for Square {
    fn area(self) -> Int { self.side * self.side }
    fn name(self) -> Str { "square" }
}

impl Square {
    fn double_side(self) -> Int { self.side * 2 }
}
```

* `trait` declares method signatures (no bodies).
* `impl Trait for Type` must implement every trait method (**E3019**); it must
  live in the module that declares `Type` (**E3025**).
* `impl Type` declares inherent methods.
* Traits are statically dispatched; there is no `dyn Trait` (**E3020**) and no
  trait bounds (**E3027**).
* `self` is the receiver, only available in methods (**E2017**).

### 7.5 Attributes and directives

```larkin
@test
fn addition_works() -> Void {
    assert(2 + 2 == 4)
}

@inline
fn fast() -> Int { 1 }

@deprecated("use compute_total instead")
fn total() -> Int { 0 }
```

| Attribute | Effect |
|---|---|
| `@test` | collected and run by `larkin test` |
| `@inline` | inlining hint |
| `@deprecated("msg")` | calling it reports **W0006** with `msg` |
| anything else | warning **W0602** |

Directives are written `#name(key: value, …)` immediately before a declaration:

```larkin
#cfg(target: "linux")
fn platform_name() -> Str { "linux" }
```

The only active condition is `target`, with the values `"linux"`, `"macos"` and
`"windows"`. Declarations whose condition does not match are skipped before name
resolution. Unknown directives produce **W0603**.

## 8. Patterns and match

```larkin
fn describe(value: Int) -> Str {
    match value {
        0 => "zero",
        1..9 => "single digit",        // inclusive: 9 matches
        10..99 if value % 2 == 0 => "even two-digit",
        _ => "something else",
    }
}
```

Pattern forms:

| Pattern | Matches |
|---|---|
| `_` | anything, binds nothing |
| `name` | anything, binds it to an immutable local |
| `1`, `"x"`, `'c'`, `true` | exactly that literal |
| `-1` | exactly that negative integer |
| `1..9`, `-9..-1` | an inclusive integer range (bounds may be negative) |
| `Variant` / `Variant(p…)` / `Enum::Variant(p…)` | an enum variant and its payload |
| `(p1, p2)` | a tuple with matching elements |
| `nil` | the absent case of an optional |

Match rules:

* Arms are tried in order; the first matching arm wins.
* A guard (`if expr`) is checked after the pattern binds and must be `Bool`.
* Arms must all have the same type when `match` is used as an expression
  (**E3011**).
* The match must be exhaustive for the subject type (**E3012**). A wildcard `_`
  or a binding is exhaustive; an optional subject must cover `nil` or have a
  wildcard.
* Patterns must be type-compatible with the subject (**E3024**).
* Range patterns are **inclusive** (`1..9` includes 9), unlike slice ranges which
  are half-open (`a[1..3]` excludes 3). This asymmetry is deliberate: the language
  specification's digit example requires `1..9` to match 9, while slicing follows
  the usual half-open convention.
* Both bounds of a range pattern may be negative (`-9..-1`); negative literal
  patterns are written with a leading `-`.

## 9. Builtin functions

| Builtin | Signature | Notes |
|---|---|---|
| `print(value: Any)` | `Void` | writes without a newline |
| `println(value: Any)` | `Void` | writes with a newline |
| `input()` / `input(prompt: Str)` | `Str` | reads one line from stdin (without the newline); EOF yields `""` |
| `eprintln(value: Any)` | `Void` | writes to standard error with a newline |
| `len(value: Str \| array)` | `Int` | number of characters/elements |
| `push(array, value)` | `Void` | appends to a mutable array |
| `panic(message: Str)` | `Void` | aborts with runtime error **R0006** |
| `assert(condition: Bool)` / `assert(condition: Bool, message: Str)` | `Void` | **R0005** when false |
| `str(value: Any)` | `Str` | textual rendering; a `Char` is a code point, so use a one-character string for the glyph |
| `int(value: Float \| Char \| Int)` | `Int` | numeric conversion |
| `float(value: Int \| Float)` | `Float` | numeric conversion |

There is no argument access, no file I/O, no networking and no standard library
beyond this set; Larkin programs compute and print. Newer releases add `input`
(above) and the optional `std::py` Python bridge; see [v0.2.2](v0.2.2.md).

## 10. Compile-time model

* Top-level declarations are order-independent (two-pass resolution).
* A program has exactly one entry module (the `entry` file) which must define
  `fn main() -> Void` (**E2016**).
* Modules are described in [modules.md](modules.md).
* Generic instantiation is described in [generics.md](generics.md).
* The type checker runs before code generation; a program with errors never
  executes.

## 11. Unsupported constructs

The following are **not** part of Larkin and are rejected or simply absent; most
report **E3027**:

* borrow checking, lifetimes, ownership annotations — **E4xxx is reserved for a
  future borrow checker and is not implemented**;
* prefix `&` and `*` (reference/dereference operators);
* lambdas, closures and anonymous functions;
* trait bounds (`[T: Show]`) and `where` clauses;
* dynamic trait objects (`dyn Trait`), trait objects in general;
* method overloading by argument type;
* default arguments, named arguments or variadic functions;
* exceptions (`try`/`catch`), `throw`;
* string interpolation, macros, `async`/`await`, threads;
* user-defined operators, implicit conversions;
* modules declared inside functions (a file *is* a module).

See [faq.md](faq.md) for the reasoning behind these limits.


## 12. Module-level bindings and `lazy`

A module may declare top-level `let` and `mut` bindings. They are initialized
once, before the entry function runs, in source order; functions can read them
regardless of where the function appears:

```larkin
let greeting = "hi"
mut counter = 0

fn bump() -> Void {
    counter += 1
}
```

`lazy` can decorate `fn`, `let`, `mut`, `import` and `from ... import`:

```larkin
lazy let table = compute_table()   // evaluated on first read, exactly once
lazy mut cache = 0
lazy import heavy::module
```

Lazy initialization uses a one-shot state machine (Uninit / Initializing /
Ready). Concurrent first accesses execute the initializer once; other threads
wait, and a failure resets the state so the next access retries. If two lazy
bindings depend on each other, the first access reports **E0801** with the
dependency chain instead of recursing forever. Applying `lazy` to an unsupported
declaration (struct, enum, trait, impl) is **E0802**.

The v0.1 VM compiles bytecode ahead of time: "lazy function bodies" and "lazy
module loading" therefore reuse the same one-shot initialization machinery for
the observable effects (global initialization and side effects), while the code
itself is still compiled up front.
