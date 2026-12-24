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
fn  let  mut  if  else  while  for  in  return  break  continue  loop
struct  enum  impl  trait  match  import  export  as  from
try  except  finally  raise  with  class  newtype  type  super  believe
lazy
and  or  not  do  until  guard  defer  is
team  together  share  move
async  await
true  false  nil
```

`repeat` **不是**关键字：它仍是普通标识符，已有名为 `repeat` 的函数或变量继续可用。
v0.2.3 的单词运算符 `and`、`or`、`not` 是 `&&`、`||`、`!` 的别名；`do`、`until`、
`guard`、`defer`、`is` 见第 13–20 节。`team`、`together` 与 `share`（v0.2.4 预发布）也是
保留关键字；`share` 不能再用作标识符（第 21–23 节）。`move`（v0.2.4）与
`async`/`await`（v0.2.5-Snapshot2）也是保留字，见第 25–26 节。

保留的类型关键字（首字母大写，区分大小写）：

```text
Int  Float  Bool  Char  Str  Void  Any  Long  Error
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
$  (  )  [  ]  {  }  :  ;  ,  @  #  .  ?
```

`!` 既是前缀逻辑非，也是后缀可选类型解包；`?` 出现在可选类型（`T?`）与安全转换 `as?`
中。在表达式位置 `&` 与 `*` 是按位/二元运算符；在前缀位置它们是 v0.2 的受管理指针运算符
（`&x` 取地址，`*p` 解引用）。`$name` 是宏体中的参数写法。单词形式 `and`、`or`、`not`
见第 13 节。

## 2. 程序文法（EBNF）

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

关于这份文法的说明：

* `return` 表达式写作 `return [expr]`；`break` 与 `continue` 不带参数。
* `range` 是 `for` 与切片方括号使用的文法位置；范围产生内部 `Range` 值，只能作为 `for`
  的可迭代对象。
* 类型文法中的 `?` 是后缀运算符，比 `[ ]` 绑定更紧。
* 调用处的泛型实参与索引使用相同的方括号；提交规则见 [brackets.md](brackets.md)。
* `class` 与 `team` 声明可带 `export` 前缀，见第 7.5 节与第 21–22 节。
* `share` 只有作为 `together { ... }` 块的直接语句时才合法（**E2023**），并且 `together`
  块至少需要两个 `share` 语句（**E2022**）；见第 23 节。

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
| 1 | `f(x)`、`a[i]`、`a[1..2]`、`x.field`、`x.0`、`x!` | 后缀，从左到右 |
| 2 | `**` | 右结合 |
| 3 | `-x`、`!x`、`not x`、`~x`、`&x`、`*x` | 前缀，右结合 |
| 4 | `x as T`、`x as? T` | 类型转换，左结合链 |
| 5 | `*` `/` `%` | |
| 6 | `+` `-` | |
| 7 | `<<` `>>` | |
| 8 | `is`、`is not`、`not is` | 运行时类型判断 |
| 9 | `<` `<=` `>` `>=` | |
| 10 | `==` `!=` | |
| 11 | `&` | 按位与 |
| 12 | `^` | 按位异或 |
| 13 | `\|` | 按位或 |
| 14 | `&&`、`and` | 短路 |
| 15 | `\|\|`、`or` | 短路 |
| 16 | `a..b` | 范围，供 `for` 与切片使用 |
| 17 | `=`、`+=`、`-=`、`*=`、`/=`、`%=` | 赋值，右结合，语句级 |

`&&` 与 `||` 会短路：当结果已确定时不再计算右操作数。`and` 与 `or` 分别与 `&&`、`||`
处于同一层级，`not` 是与 `!` 同层的前缀一元运算符。

类型判断比关系与相等运算符、位运算符以及 `and`/`or` 绑定得**更紧**，比移位、算术、类型转换
与一元运算符更**松**。因此：

* `a and b is Int` 解析为 `a and (b is Int)`；
* `1 + 2 is Int` 解析为 `(1 + 2) is Int`；
* `a is Int == true` 解析为 `(a is Int) == true`。

要把整个判断作为布尔值取反，请写 `not (x is Int)`（或使用否定类型判断形式 `x is not Int` /
`x not is Int`）。`match` 中的范围模式写法与范围表达式相同，但为闭区间；见第 8 节。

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

按位运算符要求 `Int`。移位次数会被掩码到 `0..63`。`&&`、`||`、`!` 以及单词形式
`and`、`or`、`not` 要求 `Bool`。

```larkin
let both = true and false            // 同 `&&`
let either = false or true           // 同 `||`
let neither = not (true and true)    // 同 `!`
let still_ok = true && not false     // 符号形式与单词形式可以混用
```

`and` 与 `or` 和 `&&`/`||` 一样短路；`not` 是前缀一元运算符。`is not` 与 `not is` 是
类型判断形式（第 17 节），不是对判断结果取布尔非——后者请写 `not (value is Int)`。

### 4.5 类型转换

```larkin
let f = 3 as Float
let n = 3.9 as Int              // 3，向零截断
let c = 66 as Char              // 'B'
let code = 'B' as Int           // 66
let maybe = value as? Int       // Int? —— 运行时判断，不匹配时为 nil
```

（这里的 `value` 是一个 `Any` 值；完整示例见第 18 节。）

完整转换表见 [type-system.md](type-system.md#4-casts)。非法的转换是 **E3022**。安全转换
`as?` 是运行时类型判断，不做数值转换，见第 18 节。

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
println(str(pair.0))            // 1
```

元组用 `.0`、`.1`……（v0.2.3 的常量数字字段）访问。下标超出元组元数是 **E3029**；元组上的
非数字字段、或结构体上的数字字段是 **E2009**。数组/元组/字符串的索引越界在运行时报
**R0002**。切片见 [brackets.md](brackets.md)。解构绑定见第 19 节。

### 4.8 函数值

```larkin
fn double(n: Int) -> Int { n * 2 }

fn apply(f: fn(Int) -> Int, v: Int) -> Int { f(v) }

fn main() -> Void {
    println(str(apply(double, 21)))
}
```

具名函数可以作为值使用，匿名函数也可以捕获局部状态（见第 24 节）。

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
* `let` 也可以**解构**元组与结构体——`let (a, b) = pair`、`let Point { x, y } = p`——
  而 `let mut` 让解构出的绑定可赋值。见第 19 节。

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

循环头部也可以用元组或结构体模式**解构**每个元素；绑定不可变，作用域为循环体（v0.2.3）：

```larkin
fn main() -> Void {
    let pairs = [(1, "one"), (2, "two")]
    for (n, s) in pairs {
        println(str(n) + " " + s)
    }
}
```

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

### 6.7 `do ... while`、`do ... until` 与 `guard`

v0.2.3 增加两种后测试循环（先执行一次循环体再判断条件）以及 `guard` 语句（其 `else` 块
必须退出作用域）：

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

`do { ... } while cond` 在 `cond` 为真时继续循环；`do { ... } until cond` 在 `cond` 为假时
继续循环。`guard cond else { ... }` 在 `cond` 为假时执行 `else` 块；该块必须以 `return`、
`raise`、`break`、`continue` 结束，或以每个分支都会退出的 `if`/`match` 结束（**E2019**）。
完整说明见第 14、15 节。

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
* 特质采用静态派发；不存在 `dyn Trait`（**E3020**）。函数类型参数可带特质约束与
  `where` 子句（v0.2.5-PreRelease1，§27.1；缺少实现报 **E3030**）。
* `self` 是接收者，只在方法中可用（**E2017**）。

### 7.5 类与 team

类把字段、`init` 构造与方法和在一起；实例是引用值，子类可以覆盖方法：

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

**team** 是静态函数的命名空间（第 22 节）：

```larkin
export team Math {
    fn square(n: Int) -> Int { n * n }
}
```

两者都可以导出与导入。不使用 `self`/`super`（且不是 `init`）的方法可以通过类以
`Class::fn(...)` 调用；需要接收者的方法必须在实例上调用（**E2021**）。见第 21–23 节。

### 7.6 属性与编译器指令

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
* 元组模式与通配符与解构绑定共用；像 `Point { x, y }` 这样的结构体模式可作为
  `let`/`mut`/`for` 的解构目标（第 19 节），不能出现在 `match` 分支中。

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

除这些内建函数外没有宏或特殊形式；库功能位于标准模块（`std::io`、`std::os`、`std::sys`、
`std::json`、`std::base64`、`std::ast`、`std::network`、`std::crawler`、`std::py`、
`std::time`、`std::random`、`std::path`、`std::hash`、`std::isyu`、`std::thread`），
文档见 [stdlib.md](stdlib.md)。程序参数可通过 `fn main(argv: [Str])` 与
`std::sys::args()` 获取。

## 10. 编译期模型

* 顶层声明与顺序无关（两遍解析）。
* 一个程序只有一个入口模块（`entry` 指定的文件），它必须定义 `main`：`fn main() -> Void`
  或 `fn main(argv: [Str]) -> Void`（**E2016**）。
* 模块见 [modules.md](modules.md)。
* 泛型实例化见 [generics.md](generics.md)。
* 类型检查在代码生成之前运行；有错误的程序不会被执行。

## 11. 不支持的结构

以下内容**不属于** Larkin，要么被拒绝，要么根本不存在，大多会报 **E3027**：

* 原始指针 / 手动内存管理 —— 受管理指针（`&x`、`*p`、`&T`）、借用与所有权已在 v0.2.4
  实现（第 25 节），但指针永远不是整数，也不存在手动分配接口；
* **未实例化**的泛型函数值（`let g = f`；**E3027**）——`f::<Int>` 已支持（见第 24 节）；
* 动态特质对象（`dyn Trait`），以及一般意义上的特质对象（把特质当作类型会报 **E3020**）；
* 按参数类型重载方法/函数、泛型类；
* 具名参数或可变参数函数；
* 自定义运算符、隐式转换；
* 在函数内部声明模块（一个文件就是一个模块）。

`try`/`except`/`finally`/`raise`/`with`（v0.2）、class 与 `Long`、宏与 `std::thread`，
以及 v0.2.4 新增的静态类调用、team、`together`/`share`、匿名函数、turbofish 泛型函数值
与借用/所有权检查器、`async`/`await`，以及 v0.2.5-PreRelease1 新增的特质约束、
`where`、`const`/`static`、`switch`、字符串插值、默认参数与带类型空数组都已实现，
**不在**这份清单中。当前权威的未实现清单见 [faq.md](faq.md)。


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

## 13. 单词运算符：`and`、`or`、`not`

v0.2.3 增加了三个符号运算符的单词写法：

| 单词 | 符号 | 含义 |
|---|---|---|
| `and` | `&&` | 短路逻辑与 |
| `or` | `\|\|` | 短路逻辑或 |
| `not` | `!` | 前缀逻辑非 |

`and` 与 `or` 的优先级与 `&&`/`||` 完全相同（第 4.1 节），短路行为也相同。`not` 是要求
`Bool` 的前缀一元运算符。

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

单词形式是保留关键字；把 `and`、`or`、`not` 用作标识符的程序必须改名（**E1015**）。`not`
还参与否定类型判断 `x is not T` 与 `x not is T`（第 17 节）；要把整个判断作为布尔值取反，
请写 `not (x is T)`。`repeat` 仍然是普通标识符，不是关键字。

## 14. `do ... while` 与 `do ... until`

```text
do { body } while cond      # cond 为真时重复
do { body } until cond      # cond 为假时重复
```

循环体先执行一次，再判断条件，因此循环至少运行一次。`while cond` 在 `cond` 为 `true` 时
继续；`until cond` 在 `cond` 为 `false` 时继续，条件变为 `true` 时停止。条件必须是 `Bool`
（**E3004**）。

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

* `continue` 跳到条件判断处，而不是循环体开头；`break` 正常离开循环。
* 每轮迭代结束后都会判断条件，包括由 `continue` 结束的迭代。
* `while`/`until` 子句可以写在结束 `}` 的下一行。
* 循环是 `Void` 类型的表达式，通常作为语句使用。
* 与 `if`、`while` 一样，条件解析时没有结构体字面量歧义，因此 `do { ... } while flags[0]`
  可以安全书写。
* `do` 循环不为条件引入新作用域：循环之前声明的 `n` 在循环体与条件中都可见。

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

`guard` 是语句。它求值 `cond`：条件为 `true` 时什么也不做，继续执行下一条语句；条件为
`false` 时执行 `else` 块。`cond` 必须是 `Bool`（**E3004**），且 `else` 是必需的。

`else` 块必须**退出作用域**，当它的最后一个条目是以下之一时才算合法：

* `return`、`raise`、`break` 或 `continue`；
* 带 `else` 且两个分支都会退出的 `if`；
* 没有守卫且每个分支都会退出的 `match`；
* 最后一个条目会退出的块。

能继续执行到下一条语句的块会以 **E2019**（`guard` else block must exit）拒绝。循环内的
`guard` 可以在 `else` 块中使用 `break` 或 `continue`。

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

所有分支都会退出的 `else` 块同样合法：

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

`guard` 不能作为表达式使用，也不能替代产出值的 `if`；它是提前退出检查。

## 16. `defer`

```text
defer { ... }            # 块形式
defer expr               # 单表达式形式
```

`defer` 登记在离开外层块时执行的清理工作。它是语句，不产生值。

块退出时——执行到末尾，或通过 `return`、`raise`、`break`、`continue` 离开——被延迟的主体
会执行。同一个块中的多个 `defer` 按**后进先出**顺序执行：最后登记的最先运行。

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

规则：

* 主体在**退出时**运行，而不是在 `defer` 语句处运行。它可以读取书写 `defer` 时在作用域内
  的绑定（参数与更早的局部变量）；在它之后引入的绑定对它不可见。
* 被延迟的清理工作在控制流真正到达调用方/下一条语句之前运行；`defer` 主体不会改变块或
  函数的结果。
* `defer` 主体内的 `return`、`break`、`continue` 会以 **E2020**
  （`defer body cannot use <keyword>`）拒绝；块内允许调用函数与 `raise`。
* 循环体内的 `defer` 在每轮迭代离开循环体时运行，包括 `continue` 与 `break` 时。
* `defer` 通过降级为嵌套的 `try`/`finally` 块实现，因此依赖 v0.2.3 关于 `finally` 在提前
  退出时执行的保证（第 20 节）。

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

## 17. 运行时类型判断：`is`、`is not`、`not is`

```larkin
let b: Bool = value is Type
let c: Bool = value is not Type
let d: Bool = value not is Type       // 与 `value is not Type` 相同
```

`is` 在**运行时**用类型测试值并返回 `Bool`。`is not` 与 `not is` 是等价的否定形式。类型
判断从不抛出错误，也不转换值。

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

### 17.1 支持的目标

| 目标 | `is` 匹配的内容 |
|---|---|
| `Any` | 任意值 |
| `Int` | 任意整数运行时值——`Int`、`Char`、`Long` 共用一种整数表示，因此 `'a' is Int` 与 `1L is Int` 均为 `true` |
| `Float`、`Bool`、`Str`、`Error` | 对应运行时类型的值 |
| class `C` | `C` 的实例以及 `C` 的任意子类的实例 |
| struct `S` | 结构体类型为 `S` 的值 |
| enum `E` | 枚举类型为 `E` 的值 |
| `[T]` | 所有元素都匹配 `T` 的数组；空数组匹配任意 `[T]` |
| `(T1, T2, ...)` | 元数相同、各位置元素类型分别匹配的元组 |
| `T?`（仅用于 `is`） | `nil`，或匹配 `T` 的值 |

`Error` 匹配运行时错误值（`CustomError` 与内建错误）。

### 17.2 不支持的目标与泛型擦除

以下目标无法在运行时判断，会报 **E3028**：

* `Char` 与 `Long`（它们共用整数表示；请改为测试 `Int`）；
* `Void`；
* 像 `T` 这样的泛型类型参数；
* 像 `Int::Signed` 这样的子类别类型；
* 函数类型或指针类型。

被测类型中的泛型实参会被擦除：只比较基础 class、struct 或 enum 名。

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

### 17.3 优先级

`is`、`is not` 与 `not is` 比关系与相等运算符、位运算符以及 `&&`/`||`/`and`/`or` 绑定得
更紧，比移位、算术、`as`/`as?` 与一元运算符更松（第 4.1 节）。在这些位置不需要给类型
判断加括号：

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

要把整个判断作为布尔值取反，请写 `not (value is Int)`；`value is not Int` 与
`value not is Int` 是否定类型判断形式。

## 18. 安全转换：`as?`

```larkin
let maybe: T? = expr as? T
```

`as?` 与 `is` 一样在运行时测试值，并返回 `T?`：匹配时得到该值，不匹配时得到 `nil`。它
从不抛出错误，也不做数值或值转换。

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
    println(str(value as? Float))    // nil：不做数值转换
}
```

```text
integer 41
not an integer
nil
```

* 支持的目标与 `is` 相同（第 17.1 节）。
* 可选类型作为目标会被拒绝：`x as? Int?` 报 **E3028**。需要判断 `nil` 时请用带可选目标的
  `is`。
* 即使源值的静态类型已经是 `T`，结果类型仍是 `T?`；用 `!` 或 `match` 取出值。
* `as?` **不是**数值转换：`1 as? Float` 得到 `nil`，因为运行时值是整数；这种情况请用
  `as`。
* 由于 `Int` 匹配所有整数运行时值，`('a' as? Int)` 得到 `97`；需要字符时请显式使用
  `as Char`。
* 泛型实参与 `is` 一样会被擦除：当 `b` 持有 `Box[Int]` 时，`b as? Box[Str]` 也会成功。

## 19. 解构绑定与元组字段访问

### 19.1 `let` / `mut` 解构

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

文法：

```text
binding_target = IDENT | "_" | tuple_pattern | struct_pattern ;
tuple_pattern  = "(" binding_target { "," binding_target } ")" ;
struct_pattern = path "{" [ struct_field { "," struct_field } [ "," ] ] "}" ;
struct_field   = IDENT [ ":" binding_target ] ;
```

* **元组模式**必须与元组的元数及元素类型一致，否则是 **E3024**；模式可以任意深度嵌套。
* **结构体模式**写出结构体名，允许 `mod::Point` 这样的模块限定。`field` 以字段名绑定局部
  变量；`field: target` 重命名或嵌套绑定；`field: _` 忽略该字段。模式写出的结构体与值的
  类型不同是 **E3024**；未知字段是 **E2009**；重复字段是 **E2011**。
* `_` 是通配符，不绑定任何名字。
* 除非用 `let mut` 声明，否则绑定不可变：`let mut (a, b) = (1, 2)` 让两个绑定都可赋值。
* 可选类型标注写在模式之后：`let (a, b): (Int, Str) = pair`。
* 初始化表达式只求值一次；随后每个绑定取得对应的元素或字段。

### 19.2 `for` 解构

`for` 接受同样的元组与结构体模式；循环绑定不可变，作用域为循环体。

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

### 19.3 元组字段访问 `.N`

元组元素用常量数字字段读取：`pair.0`、`pair.1`……。下标必须是 `0..arity-1` 范围内的
字面量。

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

* 下标超出元组元数是 **E3029**。
* 元组上的非数字字段、或结构体上的数字字段是 **E2009**。
* 下标是编译期常量，不是运行时计算的表达式；位置动态时请使用 `match` 或解构。

## 20. 提前退出时的 `finally`

v0.2.3 修复了 `finally`：现在从 `try` 块退出的每种方式都会执行它，包括 `return`、`break`
与 `continue`（此前只覆盖正常执行完毕和抛出错误）。`with` 块与 `defer` 使用同一套机制。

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

退出路径上每个外层 `try` 的 `finally` 块都会在控制转移之前执行。`return`、`break` 或
`continue` 无法跳过 `finally` 块；这正是 `defer` 所依赖的保证（第 16 节）。

## 21. 静态类调用（`Class::fn`）

类方法中，方法体不引用 `self` 或 `super` 且不是 `init` 的方法称为**静态**方法：它可以
通过类调用，而不必在实例上调用。类必须可见（同一模块，或通过任意导入形式导入）。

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

* `Class::fn(args)` 在定义模块与跨模块都可用：`import lib` 后写
  `lib::MathUtil::square(4)`；`import { MathUtil } from lib` 或 `import lib::MathUtil`
  后写 `MathUtil::square(4)`；`import lib as l` 后写 `l::MathUtil::square(4)`；
  `import * from lib` 与 `from lib import MathUtil` 也会绑定类名。
* 静态调用可以**继承**：给定 `class More(Util)`（或 `class More(lib::MathUtil)`），
  `More::square(4)` 会调用基类的静态方法。
* 通过类调用使用 `self`/`super` 的方法，或调用 `init`，会报 **E2021**
  （`Class::fn` 是实例方法，需要接收者）。
* 实例调用（如 `dog.speak()`、`c.bump()`）保持不变。
* 静态方法内部没有 `self`；所有可通过 `Class::fn` 调用的方法都遵循这一规则。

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
    println(str(More::square(5)))            // 25：继承的静态调用
}
```

## 22. team（团队命名空间）

`team` 把一组函数组织在一个静态命名空间下。它不是类型也不是值：不能实例化、存储、作为
参数传递或在类型位置使用。

```larkin
team Math {
    fn square(n: Int) -> Int { n * n }

    fn sum_squares(a: Int, b: Int) -> Int {
        square(a) + square(b)      // 同级调用：无限定
    }
}

fn main() -> Void {
    println(str(Math::square(4)))          // 16
    println(str(Math::sum_squares(3, 4)))  // 25
}
```

* `[export] team Name { fn ... }` 声明 team。函数以 `Team::fn(args)` 调用；同一 team 内
  声明的函数互相调用时不需要限定名。
* `export team` 导出该命名空间。所有能绑定类的导入形式也会绑定 team：`import lib`
  （`lib::Math::square(4)`）、`import lib as l`（`l::Math::square(4)`）、
  `import { Math } from lib`（`Math::square(4)`）、`from lib import Math`、
  `import lib::Math` 与 `import * from lib`。
* team 函数是静态的（没有接收者）：不能使用 `self` 或 `super`。使用 `self` 的 team 函数
  无法调用（**E2021**）。
* 把 team 当作值或类型使用——`Math(...)`、`let m = Math`、把 `Math` 传给函数、
  `let m: Math = ...`——会报 **E2024**：team 不是值。
* team 没有字段、构造函数、实例方法或继承。

## 23. `together` 与 `share`

`together` 从左到右求值两个或更多 `share` 贡献，并把它们作为元组返回。它是把值收集进
元组的普通单线程求值，不是并发。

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

* `together { share expr; ... }` 是表达式。每个 `share expr` 按源码顺序贡献一个元组元素：
  上面的表达式类型是 `(Int, Int)`；三个 `share` 项产生 3 元组。
* `share` 必须是 `together` 块的**直接语句**。在任何 `together` 之外使用 `share`，或在
  `together` 内把它嵌套进另一个块（`if`、循环、函数体），都会报 **E2023**；请把条件写进
  被共享的表达式内：`share if ok { 1 } else { 0 }`。
* `share` 语句少于两个会报 **E2022**：只有一个贡献的 `together` 块无法组成元组。只有
  一个值时请直接写表达式（或使用普通块）。
* 结果是普通元组：可以用 `let (a, b) = together { ... }` 解构（第 19 节）、访问
  `.0`/`.1`（第 19.3 节），或在表达式中使用。
* `share` 是保留关键字（第 1.3 节），不能用作标识符。

```larkin
fn main() -> Void {
    let three = together {
        share 1
        share 2
        share 2 + 1
    }
    println(str(three.0))    // 1
    println(str(three.2))    // 3

    let one = 7              // 单个值不需要 together
    println(str(one))
}
```

## 24. 匿名函数与泛型函数值

### 24.1 语法

在表达式位置，`fn` 开启一个**匿名函数**（lambda）：

```larkin
fn(x: Int) -> Int { x + 1 }
fn(x) { x * 2 }            // 由函数类型推断参数/返回类型
fn() -> Void { println("hi") }
```

一般形式是 `fn(params) -> Ret { body }`；`-> Ret` 可省略，当期望类型是函数类型（如
`let f: fn(Int) -> Int = fn(x) { x + 1 }`）时参数类型也可省略。否则返回类型默认为
`Void`，省略参数类型会报错。这与函数**类型**语法 `fn(Int) -> Int` 不冲突：类型表达式只在
需要类型的位置解析（第 4 节）。函数体是普通的以表达式为导向的块，最后一个表达式即结果，
`return` 只退出该 lambda。

### 24.2 捕获与提升

lambda 可以引用外层函数的局部变量。自由变量在闭包值创建时**按值捕获**——之后修改外层绑定
不会改变已捕获的值：

```larkin
fn make_adder(n: Int) -> fn(Int) -> Int {
    let inner = fn(x: Int) -> Int { x + n }
    inner
}
```

检查器会记录有序的捕获列表与合成的提升名 `module::__lambdaN`；代码生成发出对应的提升函数
（前导参数即捕获）以及一条 `MAKE_CLOSURE` 指令，把提升函数名与捕获值打包。没有捕获时得到的
是普通 `FnVal`。全局量、内建函数与具名函数在提升函数内部直接解析，不参与捕获。嵌套同样有效：
内层 lambda 的自由变量会成为外层 lambda 的捕获，因此提升函数可以正确串联。

### 24.3 显式实例化的泛型函数值

泛型函数本身不能直接当作一等值（`let g = f` 报 **E3027**）。用 turbofish `::<...>` 给出
显式类型实参：

```larkin
fn id[T](x: T) -> T { x }

fn main() -> Void {
    let f = id::<Int>          // fn(Int) -> Int
    println(str(f(42)))
    println(str(id::<Int>(9)))  // 也可以直接调用
}
```

`f::<Int>` 指向单态化后的 `module::id$Int` 函数；链接器按需克隆模板，因为 `fn` 常量同样算作
单态化调用点。类型实参必须具体且数量与类型参数一致（**E3016**、**E3013**）。`::<...>` 形式
刻意避开 [brackets.md](brackets.md) 记载的 `[` 歧义：`f[Int]` 仍是索引表达式，而
`f[Int](x)` 是既有的显式泛型**调用**语法。格式化器保持 `::<Int>` 紧凑，`::<` 不是新 token
或新关键字。

## 25. 借用、生命周期与所有权

### 25.1 共享借用与可变借用

`&x` 对局部绑定做共享借用，`&mut x` 做可变借用。得到的 `&T` 仍解析为 `PtrType(T)`，VM 的
受管理指针语义不变——借用检查器是 `larkin/checker.py` 中的**静态**层：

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

针对活跃借用集合检查的规则：

* 可变借用是独占的：同一绑定仍有任何借用活跃时，再取 `&mut` 报 **E4001**；对已可变借用
  的值取共享借用报 **E4002**；读写原名报 **E4003**。
* `&mut` 要求原绑定是 `mut`（**E4005**）；`&mut` 也算对绑定写入，因此不会误报既有的
  “多余的 `mut`”警告。
* 同一绑定可以同时存在任意多个共享借用。共享借用活跃时写原名同样报 **E4003**。

### 25.2 由作用域推断的生命周期

生命周期由**检查器作用域**推断，而不是标注：借用在其创建所在块的右花括号处结束。没有
`'a` 风格的生命周期语法、没有显式 drop，也没有非词法生命周期分析。`_pop_scope` 会释放该
作用域的借用。把 `&x` 返回到拥有 `x` 的函数之外会报 **E4004**（借用值生命周期不足），
修复方法是改为返回值本身。

### 25.3 `move` 所有权转移

`move expr` 转移局部绑定的所有权：

```larkin
fn main() -> Void {
    let x = 1
    let y = move x
    println(str(y))
    let x = 9        // 新的绑定让这个名字重新可用
}
```

所有权**只是静态规则**：值仍遵循 VM 的值语义，`move` 编译后就是它的操作数。移动之后，
对原名读写、借用或再次移动都报 **E4006**，直到用新的 `let` 重新绑定。移动按局部绑定
（包括参数）跟踪，而不是按类型；各函数与各 lambda 体之间彼此隔离。lambda 捕获外层局部量
算作对该绑定的一次使用，因此同样遵守借用/移动规则。

`move` 是保留关键字；`&mut` 是用两个既有 token 拼出的一元运算符，没有新增 token 类型。
格式化器保持 `&mut` 紧凑。新增 6 个诊断码（E4001–E4006）使目录达到 149 个，见
[error-codes.md](error-codes.md)。

## 26. `async` 与 `await`（v0.2.5-Snapshot2）

`async` 与 `await` 是实现**任务/future 模型**的保留字，而非栈式协程：VM 是同步
递归栈机，字节码帧不能挂起并随后恢复。

```larkin
fn work(n: Int) -> Int { return n * 3 }

fn main() -> Void {
    let task = async work(4)       // 受理调用，产生 Int 句柄
    println(str(await task))       // 等待并产生不透明的 Any 值
}
```

* `async f(args)` 要求具名函数调用；`async 1` 是解析错误（E1002）。代码生成用
  既有 `MAKE_ARRAY` 与 `CALL` 指令发出 `_async_spawn("<function>", [args])`，
  不新增操作码。
* `await task` 要求 `Int` 句柄（否则 E3007）。等待期间运行时持续驱动调度器，
  使其他就绪任务保持推进。
* 每个任务受理为带优先级与时间片的 `std::sched` 任务控制块；调度器的 `grant`
  授权工作线程启动。`std::future` 提供 `wait`、`poll`、`run`、`sleep`、`all`、
  `race`、`cancel`、`count`、`pending` 与 `stats`。结果是不透明的 `Any` 值。

规范性要求见[语言规范](specification.md)第 7.7、14.2 与 14.3 条。

## 27. 预发布 1 语法（v0.2.5-PreRelease1）

§3.1 新增六个关键字：`const`、`static`、`switch`、`case`、`default` 与
`where`，编辑器侧（Vim、Tree-sitter、VSCode TextMate、LSP 补全/hover）同步。
规范第 19 章是本批次的规范性条款。

### 27.1 特质约束与 `where`

```larkin
fn display[T: Show](x: T) -> Str where T: Show + Eq { str(x) }
```

约束挂在 `FnDecl` 上（AST 的 `TypeBound` 节点），在单态化代入后检查：每条约束
都必须存在 `impl Trait for Type` 块，否则报 `E3030`。`U::Output: Debug` 可解析
并导出到接口，但暂不检查。约束仅限函数；`struct S[T: Foo]` 仍报 `E1012`。

### 27.2 存储期

```larkin
const MAX: Int = 1024
static SEED: Int = 42
static mut COUNTER: Int = 0

fn main() -> Void {
    let p = &mut COUNTER
    *p = MAX
}
```

`const` 初值只允许字面量及对字面量的一元运算（否则 `E3031`）。`static mut`
不能用名字直接赋值（`E3032`）；应取 `&mut` 借用并按 §25 的 E4xxx 规则通过
指针写入。

### 27.3 `switch` 表达式

```larkin
switch x {
    case 1: print("one")
    case 2, 3: print("two or three")
    default: print("other")
}
```

脱糖为 `match` 分支：每个 `case` 值一条，`default` 为通配分支。`:` 与 `=>`
都可分隔分支体；`match` 本身不变。

### 27.4 字符串插值

```larkin
let name = "world"
print($"hello {name}, sum = {1 + 2}")
```

每个 `{expr}` 按普通表达式重新解析，经 `str` 转换后与字面量片段拼接。`$`
本就是标点，未新增 token 类型。花括号可嵌套；未匹配的 `{` 报 `E1007`。

### 27.5 默认参数

```larkin
fn connect(host: Str, port: Int = 8080) -> Void { ... }
connect("localhost")            // port = 8080
```

默认值必须是编译期常量表达式（否则报 `E3031`）；常量值存入模块接口的
`FnSig.defaults`，在调用点还原为字面量，因此跨模块调用同样可用。带默认值的形参
不得排在无默认值形参之前。具名参数仍未实现。

### 27.6 带类型空数组

```larkin
let xs: [Int] = []     // 合法，此前就支持
let ys = []            // E3023
let mut zs = [Int]()  // 新增：带类型空数组
push(zs, 7)
```

`[Int]()` 复用 `[ ]` 类型实参语法，并把元素类型作为检查器标注挂在空
`ArrayLit` 上。不做从后续 `push` 反推类型的延迟推断；`E3023` 的修复文本
现已给出该写法。

## 28. 预发布 2 语法（v0.2.5-PreRelease2）

### 28.1 声明式契约

```larkin
fn divide(a: Int, b: Int) -> Int
    pre { b != 0 }
    post { result > 0 }
{
    a / b
}
```

子句写在函数体之前的签名上。`pre` 条件在入口检查；`post` 条件在正常结束与每个
`return` 处检查，`result` 绑定返回值。`contract_assert 条件` 用于函数内部不变量。
条件必须是 `Bool` 表达式；子句中出现声明报 `E3034`。条件为假时抛出 `R0018`，
除非级别为 `observe`（只记录）或 `ignore`（不生成代码）。

### 28.2 前缀自增自减

```larkin
mut i = 0
++i                    // i = i + 1
--i                    // i = i - 1
let x = ++i            // 表达式的值为新值
```

只有前缀形式；操作数必须是局部绑定、索引或字段（否则 `E3033`），对不可变绑定
赋值仍报 `E2005`。

### 28.3 条件展开

```larkin
[x > 0] println(7788)          // -> if x > 0 { println(7788) }
[x > 0] { println("a"); println("b") }
```

X 使用与 `if` 条件完全相同的文法。该形式展开为无 `else` 分支的 `IfExpr`；
`[ ]` 推测解析由此在索引、切片、字面量、泛型实参之外新增第五种含义。

### 28.4 `for` 隐式绑定与 `_`

```larkin
for i in [1, 2, 3] { println(i) }   // i：块级、不可变
for mut j in [1, 2, 3] { ++j }
let (a, _) = pair
fn ignore(_: Int, y: Int) -> Int { y }
for _ in [1, 2] { println("x") }
```

`while` 没有隐式声明。不存在内置的全局 `i`：每个循环变量都是普通的块级绑定，
嵌套与线程之间不会互相干扰。

### 28.5 `larkin repl`

即时编程环境：绑定持久、末尾表达式回显、支持多行输入与错误恢复；
见 [cli.md](cli.md) 第 20 节。
