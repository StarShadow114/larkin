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
fn  let  mut  if  else  while  for  in  return  break  continue  loop
struct  enum  impl  trait  match  import  export  as  from
try  except  finally  raise  with  class  newtype  type  super  believe
lazy
and  or  not  do  until  guard  defer  is
team  together  share  move
async  await
true  false  nil
```

`repeat` is **not** a keyword: it remains an ordinary identifier and existing
code that names a function or variable `repeat` keeps working. The word
operators `and`, `or` and `not` (v0.2.3) are aliases for `&&`, `||` and `!`, and
`do`, `until`, `guard`, `defer` and `is` are described in sections 13–20.
`team`, `together` and `share` (v0.2.4 pre-release) are reserved keywords too;
`share` can no longer be used as an identifier (sections 21–23). `move`
(v0.2.4) and `async`/`await` (v0.2.5-Snapshot2) are reserved too; see
sections 25–26.

Reserved type keywords (capitalised, case-sensitive):

```text
Int  Float  Bool  Char  Str  Void  Any  Long  Error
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
$  (  )  [  ]  {  }  :  ;  ,  @  #  .  ?
```

`!` is both prefix logical NOT and postfix optional unwrap; `?` appears in
optional types (`T?`) and in the safe cast `as?`. In expression position `&` and
`*` are the bitwise/binary spellings; in prefix position they are the managed
pointer operators of v0.2 (`&x` address-of, `*p` dereference). `$name` is the
parameter form inside a macro body. The word spellings `and`, `or`, `not` are
described in section 13.

## 2. Program grammar (EBNF)

```ebnf
program        = { declaration } EOF ;

declaration    = { attribute } { directive } core_decl ;
core_decl      = import_decl
               | [ "export" ] fn_decl
               | [ "export" ] struct_decl
               | [ "export" ] enum_decl
               | [ "export" ] trait_decl
               | [ "export" ] class_decl
               | [ "export" ] team_decl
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

class_decl     = "class" IDENT [ "(" type ")" ] "{" { class_member } "}" ;
class_member   = "let" IDENT ":" type | fn_decl ;
team_decl      = "team" IDENT "{" { fn_decl } "}" ;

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
               | match_expr | together_expr | block ;

if_expr        = "if" expr block [ "else" ( if_expr | block ) ] ;
while_expr     = "while" expr block ;
for_expr       = "for" IDENT "in" range block ;
loop_expr      = "loop" block ;
together_expr  = "together" "{" { share_stmt } "}" ;
share_stmt     = "share" expr [ ";" ] ;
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
* `class` and `team` declarations may be prefixed with `export` and are
  described in section 7.5 and sections 21–22.
* `share` is only valid as a direct statement of a `together { ... }` block
  (**E2023**), and a `together` block needs at least two `share` statements
  (**E2022**); see section 23.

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
| 1 | `f(x)`, `a[i]`, `a[1..2]`, `x.field`, `x.0`, `x!` | postfix, left to right |
| 2 | `**` | right-associative |
| 3 | `-x`, `!x`, `not x`, `~x`, `&x`, `*x` | prefix, right-associative |
| 4 | `x as T`, `x as? T` | cast, left-associative chain |
| 5 | `*` `/` `%` | |
| 6 | `+` `-` | |
| 7 | `<<` `>>` | |
| 8 | `is`, `is not`, `not is` | runtime type test |
| 9 | `<` `<=` `>` `>=` | |
| 10 | `==` `!=` | |
| 11 | `&` | bitwise and |
| 12 | `^` | bitwise xor |
| 13 | `\|` | bitwise or |
| 14 | `&&`, `and` | short-circuit |
| 15 | `\|\|`, `or` | short-circuit |
| 16 | `a..b` | range, used by `for` and slices |
| 17 | `=`, `+=`, `-=`, `*=`, `/=`, `%=` | assignment, right-associative, statement level |

`&&` and `||` short-circuit: the right operand is not evaluated when the result
is already known. `and` and `or` share the level of `&&` and `||` respectively,
and `not` is a prefix unary operator at the same level as `!`.

Type tests bind **tighter** than the relational and equality operators, the
bitwise operators and `and`/`or`, and **looser** than shifts, arithmetic, casts
and unary operators. So:

* `a and b is Int` parses as `a and (b is Int)`;
* `1 + 2 is Int` parses as `(1 + 2) is Int`;
* `a is Int == true` parses as `(a is Int) == true`.

To negate a whole test as a boolean value, use `not (x is Int)` (or the negated
type-test forms `x is not Int` / `x not is Int`). A range pattern in `match` is
written the same way as a range expression but is inclusive; see section 8.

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
`&&`, `||`, `!` and their word spellings `and`, `or`, `not` require `Bool`.

```larkin
let both = true and false            // same as `&&`
let either = false or true           // same as `||`
let neither = not (true and true)    // same as `!`
let still_ok = true && not false     // symbolic and word forms may be mixed
```

`and` and `or` short-circuit exactly like `&&` and `||`; `not` is a prefix unary
operator. `is not` and `not is` are type-test forms (section 17), not the
boolean negation of a test — write `not (value is Int)` for that.

### 4.5 Casts

```larkin
let f = 3 as Float
let n = 3.9 as Int              // 3, truncates
let c = 66 as Char              // 'B'
let code = 'B' as Int           // 66
let maybe = value as? Int       // Int? — runtime test, nil on mismatch
```

(Here `value` is an `Any` value; see section 18 for a complete example.)

See [type-system.md](type-system.md#4-casts) for the complete conversion table.
Invalid casts are **E3022**. The safe cast `as?` is a runtime type test and does
no numeric conversion; it is described in section 18.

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
println(str(pair.0))            // 1
```

Tuples are indexed with `.0`, `.1`, … — a constant numeric field (v0.2.3). An
index outside the tuple's arity is **E3029**; a non-numeric field on a tuple, or
a numeric field on a struct, is **E2009**. Array/tuple/string index out of bounds
is **R0002** at runtime. Slicing is described in [brackets.md](brackets.md).
Destructuring bindings are described in section 19.

### 4.8 Function values

```larkin
fn double(n: Int) -> Int { n * 2 }

fn apply(f: fn(Int) -> Int, v: Int) -> Int { f(v) }

fn main() -> Void {
    println(str(apply(double, 21)))
}
```

Named functions can be used as values, and anonymous functions can capture local state (section 24).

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
* `let` also **destructures** tuples and structs — `let (a, b) = pair`,
  `let Point { x, y } = p` — and `let mut` makes the destructured bindings
  assignable. See section 19.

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

The loop header may also **destructure** each element with a tuple or struct
pattern; the bindings are immutable and scoped to the loop body (v0.2.3):

```larkin
fn main() -> Void {
    let pairs = [(1, "one"), (2, "two")]
    for (n, s) in pairs {
        println(str(n) + " " + s)
    }
}
```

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

### 6.7 `do ... while`, `do ... until` and `guard`

v0.2.3 adds two post-tested loop forms, which run the body once before testing
the condition, and a `guard` statement whose `else` block must exit the scope:

```larkin
fn main() -> Void {
    let mut n = 0
    do {
        n = n + 1
    } until n == 2
    println(str(n))        // 2

    guard n == 2 else {
        return
    }
    println("ok")
}
```

`do { ... } while cond` repeats while `cond` is true; `do { ... } until cond`
repeats while `cond` is false. `guard cond else { ... }` runs the `else` block
when `cond` is false; that block must end in `return`, `raise`, `break`,
`continue`, or an `if`/`match` all of whose branches exit (**E2019**). Full
details are in sections 14 and 15.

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
* Traits are statically dispatched; there is no `dyn Trait` (**E3020**).
  Function type parameters may carry trait bounds and `where` clauses
  (v0.2.5-PreRelease1, §27.1; missing implementations are **E3030**).
* `self` is the receiver, only available in methods (**E2017**).

### 7.5 Classes and teams

A class bundles fields, an `init` constructor and methods; instances are
reference values and subclasses can override methods:

```larkin
export class Animal {
    let name: Str

    fn init(name: Str) -> Void { self.name = name }
    fn speak(self) -> Str { "..." }
}

export class Dog(Animal) {
    fn init(name: Str) -> Void { super.init(name) }
    fn speak(self) -> Str { "woof" }
}

fn main() -> Void {
    let dog = Dog("rex")
    println(dog.speak())       // woof
}
```

A **team** is a namespace of static functions (section 22):

```larkin
export team Math {
    fn square(n: Int) -> Int { n * n }
}
```

Both can be exported and imported. Methods that never use `self`/`super` (and
are not `init`) can be called through the class with `Class::fn(...)`; methods
that need a receiver must be called on an instance (**E2021**). See sections
21–23.

### 7.6 Attributes and directives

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
* Tuple patterns and the wildcard are shared with destructuring bindings;
  struct patterns such as `Point { x, y }` are accepted as destructuring targets
  in `let`/`mut`/`for` (section 19), not inside `match` arms.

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

There are no macros or special forms beyond these builtins; library functionality
lives in the standard modules (`std::io`, `std::os`, `std::sys`, `std::json`,
`std::base64`, `std::ast`, `std::network`, `std::crawler`, `std::py`, `std::time`,
`std::random`, `std::path`, `std::hash`, `std::isyu`, `std::thread`), documented in
[stdlib.md](stdlib.md). Program arguments are available through
`fn main(argv: [Str])` and `std::sys::args()`.

## 10. Compile-time model

* Top-level declarations are order-independent (two-pass resolution).
* A program has exactly one entry module (the `entry` file) which must define
  `main`: either `fn main() -> Void` or `fn main(argv: [Str]) -> Void`
  (**E2016**).
* Modules are described in [modules.md](modules.md).
* Generic instantiation is described in [generics.md](generics.md).
* The type checker runs before code generation; a program with errors never
  executes.

## 11. Unsupported constructs

The following are **not** part of Larkin and are rejected or simply absent; most
report **E3027**:

* raw pointers / manual memory management — managed pointers (`&x`, `*p`, `&T`),
  borrows and ownership are implemented in v0.2.4 (section 25), but the pointer
  is never an integer and no manual allocation API exists;
* *uninstantiated* generic function values (`let g = f`; **E3027**) —
  `f::<Int>` is supported (section 24);
* dynamic trait objects (`dyn Trait`), trait objects in general (**E3020** for a
  trait used as a type);
* method or function overloading by argument type, generic classes;
* named arguments or variadic functions;
* user-defined operators, implicit conversions;
* modules declared inside functions (a file *is* a module).

`try`/`except`/`finally`/`raise`/`with` (v0.2), classes and `Long`, macros,
`std::thread`, and the v0.2.4 additions (static class calls, teams,
`together`/`share`, anonymous functions, turbofish generic values and the
borrow/ownership checker) are implemented and are **not** on this list.
`async`/`await` and the v0.2.5-PreRelease1 additions (trait bounds, `where`,
`const`/`static`, `switch`, string interpolation, default arguments and typed
empty arrays) are implemented too. See
[faq.md](faq.md) for the current, authoritative limitations table.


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

## 13. Word operators: `and`, `or`, `not`

v0.2.3 adds three word spellings that are aliases of the symbolic operators:

| Word | Symbol | Meaning |
|---|---|---|
| `and` | `&&` | short-circuit logical AND |
| `or` | `\|\|` | short-circuit logical OR |
| `not` | `!` | prefix logical NOT |

`and` and `or` have exactly the precedence of `&&` and `||` (section 4.1) and
short-circuit the same way. `not` is a prefix unary operator and requires a
`Bool`.

```larkin
fn is_even(n: Int) -> Bool {
    n % 2 == 0
}

fn main() -> Void {
    let n = 4
    if n > 0 and is_even(n) {
        println("positive even")
    }
    let zero_or_negative = n <= 0 or n == 0
    println(str(zero_or_negative))
    if not (n < 0) {
        println("not negative")
    }
}
```

```text
positive even
false
not negative
```

The word forms are reserved keywords; a program that used `and`, `or` or `not`
as an identifier must rename it (**E1015**). `not` also participates in the
negated type tests `x is not T` and `x not is T` (section 17); to negate a whole
test as a boolean value, write `not (x is T)`. `repeat` is still an ordinary
identifier, not a keyword.

## 14. `do ... while` and `do ... until`

```text
do { body } while cond      # repeat while cond is true
do { body } until cond      # repeat while cond is false
```

The body executes once before the condition is tested, so the loop runs at
least once. `while cond` continues while `cond` is `true`; `until cond`
continues while `cond` is `false` and stops when it becomes `true`. The
condition must be `Bool` (**E3004**).

```larkin
fn main() -> Void {
    let mut n = 0
    do {
        n = n + 1
    } while n < 3
    println(str(n))          // 3

    let mut k = 0
    do {
        k = k + 1
    } until k == 2
    println(str(k))          // 2
}
```

* `continue` jumps to the condition test, not to the start of the body; `break`
  leaves the loop normally.
* The condition is evaluated after every iteration, including iterations ended
  by `continue`.
* A `while`/`until` clause may be written on the next line after the closing
  `}`.
* The loop is an expression of type `Void` and is normally used as a statement.
* As with `if` and `while`, the condition is parsed without struct-literal
  ambiguity, so `do { ... } while flags[0]` is safe.
* `do` loops do not introduce a new scope for the condition: `n` declared before
  the loop is visible in the body and the condition.

```larkin
fn main() -> Void {
    let mut i = 0
    let mut total = 0
    do {
        i = i + 1
        if i == 2 {
            continue
        }
        total = total + i
    } while i < 4
    println(str(total))      // 1 + 3 + 4
}
```

```text
8
```

## 15. `guard`

```text
guard cond else { ... }
```

`guard` is a statement. It evaluates `cond`; when the condition is `true` the
statement does nothing and execution continues with the next statement. When
`cond` is `false`, the `else` block runs. `cond` must be `Bool` (**E3004**) and
`else` is required.

The `else` block must **exit the scope**. It is accepted when its last item is:

* `return`, `raise`, `break` or `continue`, or
* an `if` with an `else` where both branches exit, or
* a `match` with no guards where every arm exits, or
* a block whose last item exits.

A block that can fall through to the next statement is rejected with **E2019**
(`guard` else block must exit). A `guard` inside a loop may use `break` or
`continue` in its `else` block.

```larkin
fn describe(n: Int) -> Str {
    guard n >= 0 else {
        return "negative"
    }
    if n == 0 { "zero" } else { "positive" }
}

fn main() -> Void {
    let mut i = 0
    while true {
        i = i + 1
        guard i < 3 else {
            break
        }
        println(str(i))
    }
}
```

An `else` block whose branches all exit is also accepted:

```larkin
fn check(n: Int) -> Int {
    guard n > 0 else {
        if n == 0 {
            return 0
        } else {
            return -1
        }
    }
    n * 10
}
```

`guard` cannot be used as an expression and cannot replace a value-producing
`if`; it is an early-exit check.

## 16. `defer`

```text
defer { ... }            # block form
defer expr               # single-expression form
```

`defer` registers cleanup that runs when the enclosing block is left. It is a
statement and does not produce a value.

When the block exits — by reaching its end, or by `return`, `raise`, `break` or
`continue` — the deferred bodies run. Multiple `defer` statements in one block
run in **LIFO** order: the last registered runs first.

```larkin
fn process(ok: Bool) -> Int {
    defer { println("cleanup") }
    if not ok {
        return 1
    }
    println("done")
    0
}

fn main() -> Void {
    defer { println("first registered") }
    defer { println("second registered") }
    println(str(process(true)))
}
```

```text
done
cleanup
0
second registered
first registered
```

Rules:

* The body runs at **exit time**, not at the `defer` statement. It may read
  bindings that were in scope when the `defer` was written (parameters and
  earlier locals); bindings introduced after it are not visible to it.
* Deferred work runs before control actually reaches the caller/next statement;
  the block's or function's result is not changed by the deferred body.
* `return`, `break` and `continue` inside a `defer` body are rejected with
  **E2020** (`defer body cannot use <keyword>`). Calling functions and `raise`
  are allowed inside the body.
* A `defer` inside a loop body runs for each iteration when that iteration
  leaves the body, including on `continue` and `break`.
* `defer` is implemented by lowering to nested `try`/`finally` blocks, so it
  relies on the v0.2.3 guarantee that `finally` runs on early exits (section
  20).

```larkin
fn main() -> Void {
    for i in 0..3 {
        defer { println("end " + str(i)) }
        if i == 1 {
            continue
        }
        println("body " + str(i))
    }
}
```

```text
body 0
end 0
end 1
body 2
end 2
```

## 17. Runtime type tests: `is`, `is not`, `not is`

```larkin
let b: Bool = value is Type
let c: Bool = value is not Type
let d: Bool = value not is Type       // same as `value is not Type`
```

`is` tests the **runtime** value against a type and yields a `Bool`. `is not`
and `not is` are equivalent negations. Type tests never raise and never convert
the value.

```larkin
fn kind(value: Any) -> Str {
    if value is Int {
        "int"
    } else if value is Str {
        "str"
    } else if value is not Float {
        "not a float"
    } else {
        "float"
    }
}

fn main() -> Void {
    println(kind(1))
    println(kind("hi"))
    println(kind(1.5))
    let value: Any = "text"
    println(str(value is Str))
    println(str(value not is Int))
    println(str(not (value is Int)))
}
```

```text
int
str
float
true
true
true
```

### 17.1 Supported targets

| Target | `is` matches |
|---|---|
| `Any` | every value |
| `Int` | any integer runtime value — `Int`, `Char` and `Long` share one integer representation, so `'a' is Int` and `1L is Int` are `true` |
| `Float`, `Bool`, `Str`, `Error` | values of that runtime type |
| class `C` | instances of `C` and of any subclass of `C` |
| struct `S` | values whose struct type is `S` |
| enum `E` | values whose enum type is `E` |
| `[T]` | an array all of whose elements match `T`; an empty array matches every `[T]` |
| `(T1, T2, ...)` | a tuple of the same arity with matching element types position by position |
| `T?` (only for `is`) | `nil`, or a value matching `T` |

`Error` is matched for runtime error values (`CustomError` / built-in errors).

### 17.2 Unsupported targets and generic erasure

The following targets cannot be tested at run time and report **E3028**:

* `Char` and `Long` (they share the integer representation; test `Int` instead);
* `Void`;
* a generic type parameter such as `T`;
* a subcategory type such as `Int::Signed`;
* a function type or a pointer type.

A generic argument in the tested type is erased: only the base class, struct or
enum name is compared.

```larkin
struct Box[T] {
    value: T,
}

fn main() -> Void {
    let b: Any = Box[Int] { value: 1 }
    println(str(b is Box[Int]))
    println(str(b is Box[Str]))
}
```

```text
true
true
```

### 17.3 Precedence

`is`, `is not` and `not is` bind tighter than the relational and equality
operators, the bitwise operators and `&&`/`||`/`and`/`or`, and looser than
shifts, arithmetic, `as`/`as?` and unary operators (section 4.1). No parentheses
are needed around a type test in those positions:

```larkin
let ready = true
let value: Any = 41
let ok = ready and value is Int        // ready and (value is Int)
let sum = 1 + 2 is Int                  // (1 + 2) is Int
let same = value is Int == true         // (value is Int) == true
if value is Int and not (value is Str) {
    println("an integer")
}
```

Write `not (value is Int)` to negate a whole test as a boolean value;
`value is not Int` and `value not is Int` are the negated type-test forms.

## 18. Safe casts: `as?`

```larkin
let maybe: T? = expr as? T
```

`as?` tests the value at run time exactly like `is` and returns `T?`: the value
when it matches, `nil` when it does not. It never raises and does not perform a
numeric or value conversion.

```larkin
fn describe(value: Any) -> Str {
    let n = value as? Int
    match n {
        nil => "not an integer",
        v => "integer " + str(v),
    }
}

fn main() -> Void {
    println(describe(41))
    println(describe("41"))
    let value: Any = 1
    println(str(value as? Float))    // nil: no numeric conversion
}
```

```text
integer 41
not an integer
nil
```

* The supported targets are those of `is` (section 17.1).
* An optional target is rejected: `x as? Int?` is **E3028**. Use `is` with an
  optional target if you need to test for `nil`.
* The result type is `T?` even when the source is already statically a `T`; use
  `!` or `match` to obtain the value.
* `as?` is **not** a numeric conversion: `1 as? Float` is `nil` because the
  runtime value is an integer. Use `as` for that.
* Because `Int` matches all integer runtime values, `('a' as? Int)` yields `97`;
  cast explicitly with `as Char` if the character is needed.
* Generic arguments are erased exactly as for `is`: `b as? Box[Str]` succeeds
  when `b` holds a `Box[Int]`.

## 19. Destructuring bindings and tuple field access

### 19.1 `let` / `mut` destructuring

```larkin
struct Point {
    x: Int,
    y: Int,
}

fn main() -> Void {
    let pair = (1, "one")
    let (n, label) = pair
    println(str(n) + " " + label)

    let nested = ((1, 2), 3)
    let ((a, b), c) = nested
    println(str(a + b + c))

    let p = Point { x: 3, y: 4 }
    let Point { x, y } = p
    println(str(x + y))

    let Point { x: px, y: _ } = p
    println(str(px))

    let (first, _) = pair
    println(str(first))
}
```

```text
1 one
6
7
3
1
```

Grammar:

```text
binding_target = IDENT | "_" | tuple_pattern | struct_pattern ;
tuple_pattern  = "(" binding_target { "," binding_target } ")" ;
struct_pattern = path "{" [ struct_field { "," struct_field } [ "," ] ] "}" ;
struct_field   = IDENT [ ":" binding_target ] ;
```

* **Tuple patterns** must match the tuple's arity and element types; otherwise
  **E3024**. Patterns nest to any depth.
* **Struct patterns** name the struct; a module qualifier such as `mod::Point` is
  allowed. `field` binds a local with the field's name; `field: target` renames
  or nests the binding; `field: _` ignores the field. A pattern that names a
  different struct than the value's type is **E3024**; an unknown field is
  **E2009**; a repeated field is **E2011**.
* `_` is a wildcard and binds nothing.
* Bindings are immutable unless declared with `let mut`:
  `let mut (a, b) = (1, 2)` makes both bindings assignable.
* An optional type annotation follows the pattern:
  `let (a, b): (Int, Str) = pair`.
* The initializer is evaluated once; each binding then receives its element or
  field.

### 19.2 `for` destructuring

`for` accepts the same tuple and struct patterns; loop bindings are immutable
and scoped to the loop body.

```larkin
struct Point {
    x: Int,
    y: Int,
}

fn main() -> Void {
    let pairs = [(1, "one"), (2, "two")]
    for (n, s) in pairs {
        println(str(n) + " " + s)
    }
    let points = [Point { x: 3, y: 4 }, Point { x: 5, y: 6 }]
    for Point { x, y } in points {
        println(str(x + y))
    }
}
```

```text
1 one
2 two
7
11
```

### 19.3 Tuple field access `.N`

Tuple elements are read with a constant numeric field: `pair.0`, `pair.1`, … .
The index must be a literal in `0..arity-1`.

```larkin
fn main() -> Void {
    let pair: (Int, Str) = (1, "one")
    println(str(pair.0))
    println(pair.1)
    let nested = ((1, 2), 3)
    println(str(nested.0.1))
}
```

```text
1
one
2
```

* An index outside the tuple's arity is **E3029**.
* A non-numeric field on a tuple, or a numeric field on a struct, is **E2009**.
* The index is a compile-time constant, not a computed expression; use `match`
  or destructuring when the position is dynamic.

## 20. `finally` on early exits

v0.2.3 fixes `finally` so that it runs on every exit from a `try` block,
including `return`, `break` and `continue` (previously only normal completion
and raising were covered). `with` blocks and `defer` use the same machinery.

```larkin
fn pick(n: Int) -> Int {
    try {
        if n < 0 {
            return -1
        }
        n * 2
    } finally {
        println("cleanup")
    }
}

fn main() -> Void {
    println(str(pick(5)))
    println(str(pick(-1)))
}
```

```text
cleanup
10
cleanup
-1
```

The `finally` block of every enclosing `try` on the way out runs before control
transfers. A `finally` block cannot be skipped by `return`, `break` or
`continue`; this is the guarantee `defer` builds on (section 16).

## 21. Static class calls (`Class::fn`)

A class method whose body does not reference `self` or `super`, and which is not
`init`, is **static**: it can be called through the class instead of on an
instance. The class must be visible (same module, or imported through any import
form).

```larkin
export class MathUtil {
    fn square(n: Int) -> Int { n * n }
    fn cube(n: Int) -> Int { n * n * n }
}

fn main() -> Void {
    println(str(MathUtil::square(4)))    // 16
    println(str(MathUtil::cube(3)))      // 27
}
```

* `Class::fn(args)` works in the defining module and across modules:
  `lib::MathUtil::square(4)` after `import lib`; `MathUtil::square(4)` after
  `import { MathUtil } from lib` or `import lib::MathUtil`; `l::MathUtil::square(4)`
  after `import lib as l`; `import * from lib` and `from lib import MathUtil`
  bind the class name too.
* Static calls are **inherited**: given `class More(Util)` (or
  `class More(lib::MathUtil)`), `More::square(4)` calls the base static method.
* Calling a method that uses `self`/`super`, or calling `init`, through the class
  is **E2021** (`Class::fn` is an instance method and needs a receiver).
* Instance calls such as `dog.speak()` or `c.bump()` are unchanged.
* Inside a static method, `self` is not available; the same rule applies to all
  methods that can be called via `Class::fn`.

```larkin
// lib.lk
export class MathUtil {
    fn square(n: Int) -> Int { n * n }
}

// main.lk
import lib

class More(lib::MathUtil) { }

fn main() -> Void {
    println(str(lib::MathUtil::square(4)))   // 16
    println(str(More::square(5)))            // 25: inherited static call
}
```

## 22. Teams (`team`)

A `team` groups functions under a static namespace. It is not a type or a value:
it cannot be instantiated, stored, passed as an argument or used in a type
position.

```larkin
team Math {
    fn square(n: Int) -> Int { n * n }

    fn sum_squares(a: Int, b: Int) -> Int {
        square(a) + square(b)      // sibling call: unqualified
    }
}

fn main() -> Void {
    println(str(Math::square(4)))          // 16
    println(str(Math::sum_squares(3, 4)))  // 25
}
```

* `[export] team Name { fn ... }` declares a team. Functions are called as
  `Team::fn(args)`; functions declared in the same team call each other
  unqualified.
* `export team` exports the namespace. All import forms that bind classes also
  bind teams: `import lib` (`lib::Math::square(4)`), `import lib as l`
  (`l::Math::square(4)`), `import { Math } from lib` (`Math::square(4)`),
  `from lib import Math`, `import lib::Math`, and `import * from lib`.
* Team functions are static (there is no receiver): they cannot use `self` or
  `super`. A team function that uses `self` is not callable (**E2021**).
* Using a team as a value or type — `Math(...)`, `let m = Math`, passing `Math`
  to a function, `let m: Math = ...` — is **E2024**: a team is not a value.
* Teams have no fields, constructors, instance methods or inheritance.

## 23. `together` and `share`

`together` evaluates two or more `share` contributions from left to right and
returns them as a tuple. It is plain single-threaded evaluation that collects
values into a tuple, not concurrency.

```larkin
fn main() -> Void {
    let (sum, product) = together {
        share 2 + 3
        share 2 * 3
    }
    println(str(sum))       // 5
    println(str(product))   // 6
}
```

* `together { share expr; ... }` is an expression. Each `share expr` contributes
  one tuple element, in source order: the expression above has type
  `(Int, Int)`; three `share` items produce a 3-tuple.
* `share` must be a **direct statement** of the `together` block. `share`
  outside any `together`, or nested inside another block (`if`, loop, function
  body) within a `together`, is **E2023**; put the condition inside the shared
  expression instead:
  `share if ok { 1 } else { 0 }`.
* Fewer than two `share` statements is **E2022**: a `together` block with one
  contribution has no tuple to form. For a single value, write the expression
  directly (or use a block).
* The result is an ordinary tuple: destructure it with
  `let (a, b) = together { ... }` (section 19), access `.0`/`.1` (section 19.3),
  or use it in expressions.
* `share` is a reserved keyword (section 1.3); it cannot be used as an
  identifier.

```larkin
fn main() -> Void {
    let three = together {
        share 1
        share 2
        share 2 + 1
    }
    println(str(three.0))    // 1
    println(str(three.2))    // 3

    let one = 7              // a single value does not need together
    println(str(one))
}
```

## 24. Anonymous functions and generic function values

### 24.1 Syntax

In expression position, `fn` starts an **anonymous function** (lambda):

```larkin
fn(x: Int) -> Int { x + 1 }
fn(x) { x * 2 }            // parameter/return types inferred from a fn type
fn() -> Void { println("hi") }
```

The general form is `fn(params) -> Ret { body }`; `-> Ret` may be omitted, and
parameter types may be omitted when the expected type is a function type such as
`let f: fn(Int) -> Int = fn(x) { x + 1 }`. Otherwise the return type defaults to
`Void`, and an omitted parameter type is an error. This does not clash with the
function *type* syntax `fn(Int) -> Int`: type expressions are parsed only where a
type is expected (section 4). The body is an ordinary expression-oriented block,
so its last expression is the result, and `return` exits the lambda only.

### 24.2 Captures and lifting

A lambda may reference locals of the enclosing function. Free locals are
**captured by value** when the closure value is created — later mutation of the
outer binding does not change the captured value:

```larkin
fn make_adder(n: Int) -> fn(Int) -> Int {
    let inner = fn(x: Int) -> Int { x + n }
    inner
}
```

The checker records an ordered capture list and a synthetic lifted name
`module::__lambdaN`; codegen emits a matching lifted function whose leading
parameters are the captures, plus a `MAKE_CLOSURE` opcode that bundles the
lifted name with the captured values. With no captures the value is an ordinary
`FnVal`. Globals, builtins and named functions are resolved inside the lifted
function and are not captured. Nesting works: a nested lambda's free names become
captures of the enclosing lambda, so the lifted functions chain correctly.

### 24.3 Explicitly instantiated generic function values

A generic function is not a first-class value by itself (`let g = f` is
**E3027**). Give explicit type arguments with the turbofish `::<...>`:

```larkin
fn id[T](x: T) -> T { x }

fn main() -> Void {
    let f = id::<Int>          // fn(Int) -> Int
    println(str(f(42)))
    println(str(id::<Int>(9)))  // also valid as a call
}
```

`f::<Int>` names the monomorphised `module::id$Int` function; the linker clones
the template on demand because `fn` constants count as monomorphisation call
sites. Type arguments must be concrete and match the number of type parameters
(**E3016**, **E3013**). The `::<...>` form deliberately avoids the `[` ambiguity
documented in [brackets.md](brackets.md): `f[Int]` remains an index expression,
while `f[Int](x)` is the existing explicit generic *call* syntax. The formatter
keeps `::<Int>` compact and `::<` is not a new token or keyword.

## 25. Borrows, lifetimes and ownership

### 25.1 Shared and mutable borrows

`&x` borrows a local binding shared, `&mut x` borrows it mutably. The resulting
`&T` still resolves to `PtrType(T)` and the VM's managed pointer semantics are
unchanged — the borrow checker is a **static** layer in `larkin/checker.py`:

```larkin
fn main() -> Void {
    mut x = 1
    {
        let p = &mut x
        *p = 2
        println(str(*p))
    }
    let q = &x
    println(str(*q))
}
```

Rules, checked against the set of active borrows:

* A mutable borrow is exclusive: while any borrow of the binding is active, a
  second `&mut` is **E4001**; a shared borrow of a mutably borrowed binding is
  **E4002**; reading (or writing) the original name is **E4003**.
* `&mut` requires a `mut` binding (**E4005**); a `&mut` also counts as a write
  of the binding, so the existing "unnecessary `mut`" warning stays quiet.
* Any number of shared borrows of one binding may coexist. Writing through the
  original name while a shared borrow is active is also **E4003**.

### 25.2 Scope-inferred lifetimes

Lifetimes are inferred from **checker scopes**, not annotations: a borrow ends
at the closing brace of the block in which it was created. There is no
`'a`-style lifetime syntax, no explicit drop and no non-lexical lifetime
analysis. `_pop_scope` releases the borrows of that scope. Returning `&x` out
of the function that owns `x` is **E4004** (borrowed value does not live long
enough); the fix is to return the value itself.

### 25.3 `move` ownership transfer

`move expr` transfers ownership of a local binding:

```larkin
fn main() -> Void {
    let x = 1
    let y = move x
    println(str(y))
    let x = 9        // a fresh binding makes the name usable again
}
```

Ownership is a **static rule only**: the value still follows the VM's value
semantics and `move` compiles to its operand. After a move, reading, writing,
borrowing or moving the original name is **E4006** until a new `let` rebinds it.
Moves are tracked per local binding (including parameters), not per type, and
they are isolated per function and per lambda body. Capturing an outer local in
a lambda counts as a use of that binding and therefore obeys the same
borrow/move rules.

`move` is a reserved keyword; `&mut` is a unary operator spelled with two
existing tokens, so no new token kind was added. The formatter keeps `&mut`
compact. Six new diagnostics (E4001–E4006) bring the catalog to 149 codes; see
[error-codes.md](error-codes.md).

## 26. `async` and `await` (v0.2.5-Snapshot2)

`async` and `await` are reserved keywords implementing a **task/future model**,
not stackful coroutines: the VM is a synchronous recursive stack machine, so a
bytecode frame cannot be suspended and later resumed.

```larkin
fn work(n: Int) -> Int { return n * 3 }

fn main() -> Void {
    let task = async work(4)       // admits the call, yields an Int handle
    println(str(await task))       // waits and yields an opaque Any value
}
```

* `async f(args)` requires a named function call; `async 1` is a parse error
  (E1002). Codegen emits `_async_spawn("<function>", [args])` using the existing
  `MAKE_ARRAY` and `CALL` instructions — no new opcode.
* `await task` requires an `Int` handle (E3007 otherwise). While waiting, the
  runtime keeps driving the scheduler so other ready tasks make progress.
* Each task is admitted as a `std::sched` task control block with a priority
  and a time quantum; the scheduler's `grant` authorises the worker to start.
  `std::future` provides `wait`, `poll`, `run`, `sleep`, `all`, `race`, `cancel`,
  `count`, `pending` and `stats`. Results are opaque `Any` values.

See the [language specification](specification.md) clauses 7.7, 14.2 and 14.3
for the normative requirements.

## 27. PreRelease 1 syntax (v0.2.5-PreRelease1)

Six keywords join §3.1: `const`, `static`, `switch`, `case`, `default` and
`where`. All six are editor-visible (Vim, Tree-sitter, VSCode TextMate, LSP
completion/hover). Specification clause 19 is normative for this batch.

### 27.1 Trait bounds and `where`

```larkin
fn display[T: Show](x: T) -> Str where T: Show + Eq { str(x) }
```

Bounds are attached to the `FnDecl` (AST `TypeBound` nodes) and checked after
monomorphisation substitution: an `impl Trait for Type` block must exist for
every bound, otherwise `E3030`. `U::Output: Debug` is parsed and exported in
the interface but not checked. Bounds are function-only; `struct S[T: Foo]`
remains `E1012`.

### 27.2 Storage durations

```larkin
const MAX: Int = 1024
static SEED: Int = 42
static mut COUNTER: Int = 0

fn main() -> Void {
    let p = &mut COUNTER
    *p = MAX
}
```

`const` initializers may only use literals and unary operators on literals
(`E3031` otherwise). A `static mut` may not be assigned by plain name
(`E3032`); take a `&mut` borrow and write through the pointer with the E4xxx
rules from §25.

### 27.3 `switch` expressions

```larkin
switch x {
    case 1: print("one")
    case 2, 3: print("two or three")
    default: print("other")
}
```

Desugars to `match` arms: one per `case` value, `default` to a wildcard arm.
Both `:` and `=>` separate the body; `match` is unchanged.

### 27.4 String interpolation

```larkin
let name = "world"
print($"hello {name}, sum = {1 + 2}")
```

Each `{expr}` is re-parsed as an ordinary expression, converted with `str`,
and concatenated with the literal parts. `$` was already punctuation, so no
new token kind was added. Braces nest; an unmatched `{` is `E1007`.

### 27.5 Default arguments

```larkin
fn connect(host: Str, port: Int = 8080) -> Void { ... }
connect("localhost")            // port = 8080
```

Defaults are compile-time constant expressions (`E3031` otherwise); the
value is stored in `FnSig.defaults` in the module interface and turned back
into a literal at the call site, so defaults work across modules too. A
parameter with a default may not precede one without a default. Named
arguments are still not implemented.

### 27.6 Typed empty arrays

```larkin
let xs: [Int] = []     // OK, already legal
let ys = []            // E3023
let mut zs = [Int]()  // new: typed empty array
push(zs, 7)
```

`[Int]()` reuses the `[ ]` type-argument syntax and carries the element type
as a checker annotation on the empty `ArrayLit`. No delayed inference from a
later `push` is performed; the `E3023` fix text now mentions this spelling.

## 28. PreRelease 2 syntax (v0.2.5-PreRelease2)

### 28.1 Declarative contracts

```larkin
fn divide(a: Int, b: Int) -> Int
    pre { b != 0 }
    post { result > 0 }
{
    a / b
}
```

Clauses sit on the signature before the body. `pre` conditions are checked on
entry; `post` conditions are checked on normal exit and on every `return`,
with `result` bound to the returned value. `contract_assert cond` checks an
invariant inside a body. Conditions must be `Bool` expressions; a clause with
a declaration reports `E3034`. A false condition raises `R0018` unless the
level is `observe` (record only) or `ignore` (no code emitted).

### 28.2 Prefix increment and decrement

```larkin
mut i = 0
++i                    // i = i + 1
--i                    // i = i - 1
let x = ++i            // expression value is the new value
```

Only the prefix form exists; the operand must be a local binding, an index or
a field (`E3033` otherwise), and assigning to an immutable binding remains
`E2005`.

### 28.3 Conditional expansion

```larkin
[x > 0] println(7788)          // -> if x > 0 { println(7788) }
[x > 0] { println("a"); println("b") }
```

`X` uses exactly the grammar of an `if` condition. The form desugars to an
`IfExpr` with no `else` branch; `[ ]` speculative parsing gains a fifth
meaning alongside indexing, slicing, literals and generic arguments.

### 28.4 Implicit `for` bindings and `_`

```larkin
for i in [1, 2, 3] { println(i) }   // i: block-scoped, immutable
for mut j in [1, 2, 3] { ++j }
let (a, _) = pair
fn ignore(_: Int, y: Int) -> Int { y }
for _ in [1, 2] { println("x") }
```

`while` has no implicit declaration. There is no built-in global `i`: every
loop variable is a normal block-scoped binding, so nesting and threads cannot
interfere.

### 28.5 `larkin repl`

Instant-programming environment with persistent bindings, echoed trailing
expressions, multi-line input and error recovery; see [cli.md](cli.md) §20.
