# 语言参考

本章描述已实现的 Larkin 语言：词法结构、文法、运算符、语句、声明与模式。它是参考手册，
不是教程；可运行的入门内容见 [getting-started.md](getting-started.md)。

## 1. 词法结构

### 1.1 源文件

源文件是 UTF-8 文本，扩展名为 `.lk`。行尾可以是 `\n`、`\r\n` 或单独的 `\r`。诊断中的
行列号从 1 开始；制表符在诊断里显示为四个空格，但在内部按一个字符计算。

### 1.2 标识符

```text
identifier = ( letter | "_" ) { letter | digit | "_" }
letter     = "A"…"Z" | "a"…"z"
digit      = "0"…"9"
```

标识符**只允许 ASCII**。非 ASCII 字母看起来像标识符，但会被 **E0009** 拒绝，从而避免
程序在视觉上产生歧义。面向用户的文本应放进字符串字面量。

### 1.3 关键字

保留的小写关键字：

```text
fn  let  mut  if  else  while  for  in  return  break  continue
struct  enum  impl  trait  match  import  export  as  from
true  false  nil
```

保留的类型关键字（首字母大写，区分大小写）：

```text
Int  Float  Bool  Char  Str  Void  Any
```

关键字不能用作标识符（**E1015**）。

### 1.4 整数字面量

```larkin
let decimal = 42
let separated = 1_000_000
let hex = 0xDEAD_BEEF
let binary = 0b1010_0001
```

数字分隔符必须夹在数字之间（`1_000` 合法，`1__0`、`_1`、`1_` 非法，**E0005**）。
`Int` 是有符号 64 位整数；大于 `2^63 - 1` 的字面量会报 **E0007**。

### 1.5 浮点字面量

```larkin
let a = 3.14
let b = 1.0
let c = 2e10
let d = 1.5e-3
```

浮点字面量需要小数点两侧都有数字（`1.` 不是浮点字面量），或者带指数部分。

### 1.6 字符串字面量

```larkin
let simple = "hello"
let escapes = "line1\nline2\ttabbed"
let unicode = "\u{1F600}"
let raw = r"C:\temp\no\escapes"
let multiline = """first line
second line"""
let raw_multiline = r"""back\slash stays"""
```

转义序列：`\n`、`\t`、`\r`、`\0`、`\\`、`\'`、`\"`，以及包含 1 到 6 个十六进制数字的
`\u{…}`。其他转义是 **E0003**；`\u{…}` 格式错误是 **E0008**；字符串在行尾前没有闭合是
**E0002**。原始字符串（`r"…"`）不处理转义。

### 1.7 字符字面量

```larkin
let a = 'a'
let newline = '\n'
let emoji = '\u{1F600}'
```

字符字面量必须恰好包含一个字符（转义按一个字符计算）。空字面量（`''`）、多字符
（`'ab'`）以及跨行书写的字面量都是 **E0004**。

**打印 `Char`：** 运行时 `Char` 以其整数 Unicode 码点存储，打印内建函数渲染的是这个
数值。因此 `print('a')` 写出的是 `97`，而不是 `a`。要打印字形，请使用单字符字符串
（例如 `"a"`）。`Char` 用于索引、比较和码点转换；人类可读的文本应使用 `Str`。

### 1.8 布尔与 nil 字面量

```larkin
let yes = true
let no = false
let absent: Int? = nil
```

`nil` 不是任何非可选类型的值（**E3017**）。

### 1.9 注释

```larkin
// 行注释
/// 文档注释，附加到下一个声明
/* 块注释 */
/* 支持嵌套 /* 的块注释 */ */
```

未闭合的块注释是 **E0006**。文档注释（`///`）会附加到其后的声明，可供工具使用。

### 1.10 运算符与标点

```text
...  **  ==  !=  <=  >=  &&  ||  ->  =>  ::  ..
+=  -=  *=  /=  %=  <<  >>  +  -  *  /  %  !  =  &  |  ^  ~  <  >
(  )  [  ]  {  }  :  ;  ,  @  #  .  ?
```

`!` 既是前缀逻辑非，也是后缀可选类型解包，由上下文决定。`&`、`*`、`~` 只能出现在下文
描述的位置；前缀 `&` 与 `*`（类似引用/指针的运算符）**未实现**，会以 **E3027** 拒绝。

## 2. 程序文法（EBNF）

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

关于这份文法的说明：

* `return` 表达式写作 `return [expr]`；`break` 与 `continue` 不带参数。
* `range` 是 `for` 与切片方括号使用的文法位置；范围产生内部 `Range` 值，只能作为 `for`
  的可迭代对象。
* 类型文法中的 `?` 是后缀运算符，比 `[ ]` 绑定更紧。
* 调用处的泛型实参与索引使用相同的方括号；提交规则见 [brackets.md](brackets.md)。

## 3. 语句与分号规则

Larkin 采用**以换行结束语句、分号可选**的规则：

* 换行结束一条语句。行末的 `;` 允许书写，但可选。
* 同一行写两条语句**必须**用 `;` 分隔，否则报 **E1009**。
* 在 `(` 和 `[` 内部换行会被**忽略**，因此调用参数和数组字面量可以跨行。
* 在 `{ }` 内部换行**有意义**：块由行组成。

合法且等价：

```larkin
let a = 1
let b = 2

let a = 1;
let b = 2;
```

非法 —— 两条语句没有分隔符（**E1009**）：

```larkin
let a = 1 let b = 2
```

合法 —— 同一行两条语句用 `;` 分隔：

```larkin
let a = 1; let b = 2
```

合法 —— 调用跨行书写，因为 `()` 内的换行被忽略：

```larkin
let total = add(
    1,
    2,
)
```

合法 —— 块中的每一行是一条语句：

```larkin
fn main() -> Void {
    let a = 1
    let b = 2
    println(str(a + b))
}
```

语句位置的表达式会丢弃其值；此处的 `;` 不影响语义：

```larkin
fn main() -> Void {
    compute();     // 值被丢弃，分号可选
    compute()      // 值同样被丢弃：main 返回 Void
}
```

### 块的值

如果块的最后一个条目是**没有**以 `;` 结束的表达式，它就是块的值：

```larkin
fn max(a: Int, b: Int) -> Int {
    if a > b { a } else { b }        // if 是块的最后一个表达式
}

fn answer() -> Int {
    42                               // 没有分号：块的值是 42
}
```

加上 `;` 会让块的值为 `Void`，于是需要返回值的函数会报 **E3026**：

```larkin
fn answer() -> Int {
    42;                              // 错误 E3026：没有返回值
}
```

## 4. 表达式

### 4.1 运算符优先级

绑定最紧的在前；除特别说明外均为左结合。

| 层级 | 运算符 | 说明 |
|---|---|---|
| 1 | `f(x)`、`a[i]`、`a[1..2]`、`x.field`、`x!` | 后缀，从左到右 |
| 2 | `-x`、`!x`、`~x` | 前缀，右结合 |
| 3 | `x as T` | 类型转换 |
| 4 | `**` | 右结合 |
| 5 | `*` `/` `%` | |
| 6 | `+` `-` | |
| 7 | `<<` `>>` | |
| 8 | `&` | 按位与 |
| 9 | `^` | 按位异或 |
| 10 | `\|` | 按位或 |
| 11 | `<` `<=` `>` `>=` | |
| 12 | `==` `!=` | |
| 13 | `&&` | 短路 |
| 14 | `\|\|` | 短路 |
| 15 | `a..b` | 范围，供 `for` 与切片使用 |
| 16 | `=`、`+=`、`-=`、`*=`、`/=`、`%=` | 赋值，右结合，语句级 |

`&&` 与 `||` 会短路：当结果已确定时不再计算右操作数。

### 4.2 算术

```larkin
let sum = 1 + 2 * 3            // 7
let power = 2 ** 3 ** 2        // 512（右结合）
let rem = 7 % 3                // 1
let neg = -5
```

* `Int` 运算为 64 位二进制补码，溢出时**回绕**。
* 整数除法向零截断；`%` 的符号与被除数一致。
* `Float` 运算遵循 IEEE-754；浮点除零得到无穷大，而不是错误。
* `Int` 的除零/取余零是运行时错误 **R0003**。
* 两个 `Str` 上的 `+` 表示拼接。
* 其他组合是 **E3003**；`Int`/`Float` 从不隐式混合（**E3002**）。

### 4.3 比较与相等

```larkin
let a = 1 < 2                  // true
let b = "a" < "b"              // true（字典序）
let c = [1, 2] == [1, 2]       // true（结构相等）
let d = 1.0 == 1               // 错误 E3002：Int 与 Float
```

数组、元组、结构体、枚举与 `Str` 的相等是结构相等。排序对 `Int`、`Float`、`Char`、
`Str` 以及元素可排序的数组/元组定义。`nil` 只能与可选类型比较。

### 4.4 布尔与按位运算符

```larkin
let both = true && false
let either = true || false
let not_true = !true
let mask = 0b1010 & 0b1100     // 按位与
let flags = 0b1010 | 0b0101    // 按位或
let flipped = 0b1010 ^ 0b1111  // 按位异或
let shifted = 1 << 4           // 16
let complement = ~0            // -1
```

按位运算符要求 `Int`。移位次数会被掩码到 `0..63`。`&&`、`||`、`!` 要求 `Bool`。

### 4.5 类型转换

```larkin
let f = 3 as Float
let n = 3.9 as Int              // 3，向零截断
let c = 66 as Char              // 'B'
let code = 'B' as Int           // 66
```

完整转换表见 [type-system.md](type-system.md#4-casts)。非法的转换是 **E3022**。

### 4.6 可选类型与解包

```larkin
let maybe: Int? = 1
let value = maybe!             // Int；若为 nil 则运行时 R0001
```

`!` 是后缀运算符，比 `as` 绑定更紧；解包非可选类型是 **E3018**。

### 4.7 数组、元组与索引

```larkin
let xs = [1, 2, 3]
let pair = (1, "one")
let first = xs[0]
let second = pair.1             // 元组按下标访问
```

元组用 `.0`、`.1`……（常量下标）访问。数组/元组/字符串的索引越界在运行时报 **R0002**。
切片见 [brackets.md](brackets.md)。

### 4.8 函数值

```larkin
fn double(n: Int) -> Int { n * 2 }

fn apply(f: fn(Int) -> Int, v: Int) -> Int { f(v) }

fn main() -> Void {
    println(str(apply(double, 21)))
}
```

具名函数可以作为值使用；Larkin 没有 lambda，也没有闭包。

## 5. `let` 绑定

```larkin
let x = 1
let mut counter = 0
let typed: Float = 1.0
let maybe: Int? = nil
let empty: [Int] = []
```

* `let` 绑定不可变；`let mut` 才可赋值。
* 绑定类型来自标注，或来自初始化表达式。
* 给不可变绑定赋值是 **E2005**；多余的 `mut` 是 **W0004**。
* `match` 内部的模式绑定始终不可变；`mut` 只用于 `let` 绑定的局部变量。
* 重新声明一个可见名字会遮蔽它，并产生 **W0005**。

## 6. 控制流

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

条件必须是 `Bool`（**E3004**）。作为语句使用时 `if` 不需要 `else`；作为表达式使用时，
两个分支必须类型相同（**E3010**）。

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

`loop` 会一直重复，直到 `break`/`return` 离开它。

### 6.4 `for`

`for` 可以遍历数组、`Str`（产生 `Char`）和范围：

```larkin
fn main() -> Void {
    for i in 0..5 {                 // 0,1,2,3,4 —— 半开区间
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

`for` 使用的范围是半开区间：`0..5` 产生 `0,1,2,3,4`。内部范围类型只能作为 `for` 的
可迭代对象。循环变量是循环体局部的不可变绑定。

### 6.5 `break` 与 `continue`

```larkin
fn main() -> Void {
    for i in 0..10 {
        if i == 3 { continue }
        if i == 6 { break }
        println(str(i))
    }
}
```

两者都作用于最内层循环。用在循环之外分别是 **E2006** / **E2007**。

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

从 `Void` 函数返回值是类型错误；非 `Void` 函数存在不返回值的路径是 **E3026**；返回类型
不符是 **E3015**；在函数之外 `return` 是 **E2008**。

## 7. 声明

### 7.1 函数

```larkin
fn add(a: Int, b: Int) -> Int {
    a + b
}

fn greet() -> Void {
    println("hi")
}

export fn public_api() -> Int { 1 }
```

参数必须写类型；`self` 只用于方法，且不写类型。返回类型可选，默认是 `Void`。只有特质
方法签名可以省略函数体（其他情况是 **E1011**）。

### 7.2 结构体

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
let q: Point = Point { y: 2, x: 1 }    // 字段顺序无关
```

说明：

* 字段之间用逗号分隔；允许末尾逗号。
* 每个字段都必须初始化（**E2010**）；重复初始化是 **E2011**。
* 结构体字面量写作“名字 + `{ field: value }`”；泛型类型先写实参：
  `Pair[Int, Str] { … }`。
* 字段访问是 `p.x`；未知字段是 **E2009**。

### 7.3 枚举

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

变体可以携带零个或多个负载值。构造使用 `Enum::Variant(payload…)`；匹配时使用变体名
（可以带限定）：

```larkin
fn area(shape: Shape) -> Int {
    match shape {
        Shape::Dot => 0,
        Shape::Circle(r) => 3 * r * r,
        Shape::Rect(w, h) => w * h,
    }
}
```

未知变体是 **E2012**。

### 7.4 特质与实现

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

* `trait` 只声明方法签名（没有函数体）。
* `impl Trait for Type` 必须实现特质的所有方法（**E3019**），并且必须位于声明 `Type`
  的模块中（**E3025**）。
* `impl Type` 声明固有方法。
* 特质采用静态派发；不存在 `dyn Trait`（**E3020**），也不支持特质约束（**E3027**）。
* `self` 是接收者，只在方法中可用（**E2017**）。

### 7.5 属性与编译器指令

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

| 属性 | 作用 |
|---|---|
| `@test` | 由 `larkin test` 收集并运行 |
| `@inline` | 内联提示 |
| `@deprecated("msg")` | 调用处报告 **W0006**，消息为 `msg` |
| 其他 | 警告 **W0602** |

编译器指令写作 `#name(key: value, …)`，紧放在它控制的声明之前：

```larkin
#cfg(target: "linux")
fn platform_name() -> Str { "linux" }
```

唯一生效的条件是 `target`，取值为 `"linux"`、`"macos"`、`"windows"`。条件不匹配的声明
在名字解析之前就被跳过。未知指令产生 **W0603**。

## 8. 模式与 match

```larkin
fn describe(value: Int) -> Str {
    match value {
        0 => "zero",
        1..9 => "single digit",        // 闭区间：9 匹配
        10..99 if value % 2 == 0 => "even two-digit",
        _ => "something else",
    }
}
```

模式形式：

| 模式 | 匹配 |
|---|---|
| `_` | 任意值，不绑定 |
| `name` | 任意值，绑定到不可变局部变量 |
| `1`、`"x"`、`'c'`、`true` | 恰好等于该字面量 |
| `-1` | 恰好等于该负整数 |
| `1..9`、`-9..-1` | 闭区间内的整数（两端均可为负） |
| `Variant` / `Variant(p…)` / `Enum::Variant(p…)` | 枚举变体及其负载 |
| `(p1, p2)` | 元素分别匹配的元组 |
| `nil` | 可选类型的“无值”情况 |

match 规则：

* 分支按顺序尝试，第一个匹配的分支生效。
* 守卫（`if expr`）在模式绑定后检查，且必须是 `Bool`。
* 当 `match` 作为表达式使用时，所有分支类型必须一致（**E3011**）。
* match 必须覆盖主题类型的所有情况（**E3012**）。通配符 `_` 或绑定模式是穷尽的；可选
  类型的主题必须覆盖 `nil` 或带通配分支。
* 模式必须与主题类型兼容（**E3024**）。
* 范围模式是**闭区间**（`1..9` 包含 9），而切片范围是**半开区间**（`a[1..3]` 不含 3）。
  这种不对称是刻意的：语言规范的示例要求 `1..9` 匹配 9，而切片遵循通用的半开约定。
* 范围模式的两端都可以为负（`-9..-1`）；负数字面量模式用前导 `-` 书写。

## 9. 内建函数

| 内建函数 | 签名 | 说明 |
|---|---|---|
| `print(value: Any)` | `Void` | 输出，不换行 |
| `println(value: Any)` | `Void` | 输出并换行 |
| `input()` / `input(prompt: Str)` | `Str` | 从 stdin 读一行（不含换行）；EOF 返回 `""` |
| `eprintln(value: Any)` | `Void` | 输出到标准错误并换行 |
| `len(value: Str \| array)` | `Int` | 字符数/元素数 |
| `push(array, value)` | `Void` | 向可变数组追加 |
| `panic(message: Str)` | `Void` | 以运行时错误 **R0006** 终止 |
| `assert(condition: Bool)` / `assert(condition: Bool, message: Str)` | `Void` | 为假时报 **R0005** |
| `str(value: Any)` | `Str` | 文本渲染；`Char` 是码点，要显示字形请用单字符字符串 |
| `int(value: Float \| Char \| Int)` | `Int` | 数值转换 |
| `float(value: Int \| Float)` | `Float` | 数值转换 |

没有参数访问、文件 I/O、网络，也没有其他标准库；Larkin 程序做的是计算与打印。

## 10. 编译期模型

* 顶层声明与顺序无关（两遍解析）。
* 一个程序只有一个入口模块（`entry` 指定的文件），它必须定义
  `fn main() -> Void`（**E2016**）。
* 模块见 [modules.md](modules.md)。
* 泛型实例化见 [generics.md](generics.md)。
* 类型检查在代码生成之前运行；有错误的程序不会被执行。

## 11. 不支持的结构

以下内容**不属于** Larkin，要么被拒绝，要么根本不存在，大多会报 **E3027**：

* 借用检查、生命周期、所有权标注 —— **E4xxx 为未来的借用检查器保留，当前未实现**；
* 前缀 `&` 与 `*`（引用/解引用运算符）；
* lambda、闭包与匿名函数；
* 特质约束（`[T: Show]`）与 `where` 子句；
* 动态特质对象（`dyn Trait`），以及一般意义上的特质对象；
* 按参数类型重载方法/函数；
* 默认参数、具名参数或可变参数函数；
* 异常（`try`/`catch`、`throw`）；
* 字符串插值、宏、`async`/`await`、线程；
* 自定义运算符、隐式转换；
* 在函数内部声明模块（一个文件就是一个模块）。

这些限制的原因见 [faq.md](faq.md)。较新版本增加了 `input`（上表）与可选的
`std::py` Python 桥接，见 [v0.2.2](v0.2.2.md)。


## 12. 模块级绑定与 `lazy`

模块可以声明顶层 `let` 与 `mut` 绑定。它们在入口函数运行之前按源码顺序初始化一次；
函数无论出现在哪里都可以读取它们：

```larkin
let greeting = "hi"
mut counter = 0

fn bump() -> Void {
    counter += 1
}
```

`lazy` 可以修饰 `fn`、`let`、`mut`、`import` 与 `from ... import`：

```larkin
lazy let table = compute_table()   // 首次读取时求值，恰好一次
lazy mut cache = 0
lazy import heavy::module
```

惰性初始化使用一次性状态机（Uninit / Initializing / Ready）。并发的首次访问只会执行
一次初始化，其他线程等待；初始化失败会把状态重置为 Uninit，下次访问重试。若两个惰性
绑定互相依赖，首次访问会报 **E0801** 并打印依赖链，而不是无限递归。`lazy` 修饰不支持的
声明（struct、enum、trait、impl）是 **E0802**。

v0.1 的 VM 采用提前编译：因此“惰性函数体”和“惰性模块加载”的**可观察语义**（全局初始化
与副作用）复用同一套一次性初始化机制，但代码本身仍在编译期生成。
