# Diagnostic Code Reference

Every diagnostic Larkin can emit is listed here. The `title`, `explain` and `help`
text for each code lives in `messages/en.yml` and `messages/zh.yml`; the CI script
`ci/check-messages.py` enforces that both tables cover exactly the same codes.

**Reading this chapter**

* The table lists every code, its severity and a one-line summary in English and
  Chinese.
* Each code then has a short **triggering** snippet and the **fixed** version.
  Snippets marked `error` / `warning` / `runtime` reproduce the diagnostic when
  compiled (or executed, for `R…` codes). Configuration snippets are YAML; cache
  snippets describe the cache state.
* `E4xxx` is the **0.2.4 borrow/ownership checker**: `&x` / `&mut x` borrows,
  scope-inferred lifetimes, `move` ownership transfer and safe managed
  pointers (`&T`, `*p`). Raw-pointer casts and manual memory management are
  still not implemented.
* Codes are never removed; a small number are reserved for planned functionality
  and marked as not reachable in v0.1. Such codes keep their catalog row and are
  documented honestly instead of showing a trigger that actually produces a
  different diagnostic.

## 1. Complete code table

| Code | Severity | English summary | 中文摘要 |
|---|---|---|---|
| E0001 | error | unexpected character | 无法识别的字符 |
| E0002 | error | unterminated string literal | 字符串字面量未闭合 |
| E0003 | error | invalid escape sequence | 无效的转义序列 |
| E0004 | error | invalid character literal | 无效的字符字面量 |
| E0005 | error | malformed numeric literal | 数字字面量格式错误 |
| E0006 | error | unterminated block comment | 块注释未闭合 |
| E0007 | error | integer literal out of range | 整数字面量超出范围 |
| E0201 | error | no entry function (test file) | 测试文件没有入口函数 |
| E0501 | error | circular import | 循环导入 |
| E0502 | error | module not found | 找不到模块 |
| E0503 | error | imported name is not exported | 导入的名字未导出 |
| E0504 | error | conflicting import name | 导入的名字冲突 |
| E0701 | error | malformed header definition | 头定义语法错误 |
| E0702 | error | invalid header value | 头定义的值类型错误 |
| E0710 | error | undeclared type subcategory | 未声明的类型子类别 |
| E0711 | error | illegal implicit subcategory conversion | 子类别非法隐式转换 |
| E0801 | error | lazy initialization cycle | 惰性初始化循环依赖 |
| E0802 | error | unsupported `lazy` target | `lazy` 修饰了不支持的目标 |
| E0008 | error | invalid unicode escape | 无效的 Unicode 转义 |
| E0009 | error | non-ASCII identifier | 标识符包含非 ASCII 字符 |
| E1001 | error | expected token | 期望某个标记 |
| E1002 | error | unexpected token | 意外的标记 |
| E1003 | error | expected expression | 期望表达式 |
| E1004 | error | expected type | 期望类型 |
| E1005 | error | expected pattern | 期望模式 |
| E1006 | error | expected identifier | 期望标识符 |
| E1007 | error | unclosed delimiter | 定界符未闭合 |
| E1008 | error | mismatched closing delimiter | 结束定界符不匹配 |
| E1009 | error | multiple statements need `;` | 同一行多条语句需要分号 |
| E1010 | error | invalid assignment target | 无效的赋值目标 |
| E1011 | error | expected function body | 期望函数体 |
| E1012 | error | invalid generic parameter list | 无效的泛型参数列表 |
| E1013 | error | invalid attribute | 无效的属性 |
| E1014 | error | invalid compiler directive | 无效的编译器指令 |
| E1015 | error | keyword used as identifier | 关键字被用作标识符 |
| E1016 | error | stray `else` | 多余的 `else` |
| E2001 | error | undefined variable | 未定义的变量 |
| E2002 | error | undefined function | 未定义的函数 |
| E2003 | error | undefined type | 未定义的类型 |
| E2004 | error | duplicate definition | 重复定义 |
| E2005 | error | assignment to immutable binding | 给不可变绑定赋值 |
| E2006 | error | `break` outside loop | `break` 不在循环中 |
| E2007 | error | `continue` outside loop | `continue` 不在循环中 |
| E2008 | error | `return` outside function | `return` 不在函数中 |
| E2009 | error | unknown field | 未知的字段 |
| E2010 | error | missing struct field | 结构体字面量缺少字段 |
| E2011 | error | duplicate struct field | 结构体字段重复 |
| E2012 | error | unknown enum variant | 未知的枚举变体 |
| E2013 | error | reserved (superseded by E0503) | 保留（由 E0503 取代） |
| E2014 | error | duplicate parameter | 参数重复 |
| E2015 | error | unresolved method | 无法解析方法 |
| E2016 | error | missing `main` | 缺少 `main` |
| E2017 | error | `self` outside method | `self` 用在方法之外 |
| E2019 | error | `guard` else block must exit | `guard` 的 else 块必须退出 |
| E2020 | error | defer body cannot use a keyword | defer 块不能使用控制转移关键字 |
| E2021 | error | `Class::fn(...)` needs a receiver | `Class::fn(...)` 需要接收者 |
| E2022 | error | `together` needs at least two `share` items | `together` 至少需要两个 `share` 项 |
| E2023 | error | `share` must be directly inside `together` | `share` 必须直接位于 `together` 块内 |
| E2024 | error | team cannot be used as a value | team 不能用作值 |
| E3001 | error | type mismatch | 类型不匹配 |
| E3002 | error | no implicit numeric conversion | 没有隐式数值转换 |
| E3003 | error | unsupported operator | 不支持的运算符 |
| E3004 | error | condition must be `Bool` | 条件必须是 `Bool` |
| E3005 | error | wrong argument count | 参数个数错误 |
| E3006 | error | argument type mismatch | 参数类型不匹配 |
| E3007 | error | not callable | 值不可调用 |
| E3008 | error | not indexable | 值不能索引 |
| E3009 | error | index must be `Int` | 索引必须是 `Int` |
| E3010 | error | `if` branch type mismatch | `if` 分支类型不匹配 |
| E3011 | error | match-arm type mismatch | match 分支类型不匹配 |
| E3012 | error | non-exhaustive match | match 未覆盖所有情况 |
| E3013 | error | type annotation required | 需要类型标注 |
| E3014 | error | reassignment type mismatch | 重新赋值类型不匹配 |
| E3015 | error | return type mismatch | 返回类型不匹配 |
| E3016 | error | generic arity mismatch | 泛型实参个数错误 |
| E3017 | error | `nil` requires optional type | `nil` 需要可选类型 |
| E3018 | error | unwrap of non-optional | 解包非可选类型 |
| E3019 | error | trait method not implemented | 特质方法未实现 |
| E3020 | error | trait used as type | 特质不能用作类型 |
| E3021 | error | not a struct | 不是结构体 |
| E3022 | error | invalid cast | 无效的类型转换 |
| E3023 | error | empty array needs annotation | 空数组需要类型标注 |
| E3024 | error | pattern type mismatch | 模式类型不匹配 |
| E3025 | error | impl for foreign type | 为外部类型实现特质 |
| E3026 | error | missing return value | 缺少返回值 |
| E3027 | error | unsupported feature | 不支持的特性 |
| E3028 | error | runtime type test not supported | 不支持该类型的运行时类型判断 |
| E3029 | error | tuple index out of range | 元组下标越界 |
| E4001 | error | mutable borrow conflicts with an active borrow | 可变借用与活跃借用冲突 |
| E4002 | error | shared borrow of a mutably borrowed value | 对已可变借用值的共享借用 |
| E4003 | error | use of a borrowed binding | 使用被借用的绑定 |
| E4004 | error | borrowed value does not live long enough | 借用值生命周期不足 |
| E4005 | error | mutable borrow of an immutable binding | 对不可变绑定的可变借用 |
| E4006 | error | use after move | 使用已移动的值 |
| E5001 | error | reserved (I/O failure only) | 保留（仅用于读取失败） |
| E5002 | error | reserved (superseded by E0503) | 保留（由 E0503 取代） |
| E5003 | error | reserved (superseded by E0504) | 保留（由 E0504 取代） |
| E5004 | error | reserved (superseded by E0501) | 保留（由 E0501 取代） |
| E5005 | error | invalid module path | 无效的模块路径 |
| E5006 | error | ambiguous import | 导入有歧义 |
| E5007 | error | private import | 导入私有条目 |
| E0601 | error | `project.yml` not found | 找不到 `project.yml` |
| E0602 | error | config type mismatch | 配置项类型错误 |
| E0603 | error | config value invalid | 配置项的值无效 |
| E0604 | error | entry file missing | 入口文件不存在 |
| E0605 | error | output path invalid | 输出路径无效 |
| E0610 | error | lock timeout | 缓存锁超时 |
| E0611 | error | YAML syntax error | YAML 语法错误 |
| W0001 | warning | unused variable | 未使用的变量 |
| W0002 | warning | unused import | 未使用的导入 |
| W0003 | warning | unreachable code | 不可达代码 |
| W0004 | warning | unnecessary `mut` | 多余的 `mut` |
| W0005 | warning | shadowed variable | 变量被遮蔽 |
| W0006 | warning | deprecated item | 条目已废弃 |
| W0007 | warning | unused private function | 未使用的私有函数 |
| W0008 | warning | unused parameter | 未使用的参数 |
| W0601 | warning | unknown project.yml field | project.yml 中的未知字段 |
| W0602 | warning | unknown attribute | 未知属性 |
| W0603 | warning | unknown directive | 未知编译器指令 |
| W0610 | warning | stale lock removed | 已清理过期锁 |
| W0611 | warning | corrupted cache entry | 缓存条目损坏 |
| W0612 | warning | cache version mismatch | 缓存格式不匹配 |
| R0001 | runtime | unwrap nil | 解包 `nil` |
| R0002 | runtime | index out of bounds | 索引越界 |
| R0003 | runtime | division by zero | 除以零 |
| R0004 | runtime | stack overflow | 调用栈溢出 |
| R0005 | runtime | assertion failed | 断言失败 |
| R0006 | runtime | panic | panic |
| R0007 | runtime | invalid slice bounds | 切片边界无效 |
| R0008 | runtime | dynamic type error | 动态类型错误 |
| R0009 | runtime | Long value does not fit in Int | Long 值超出 Int 范围 |
| R0010 | runtime | dead pointer dereference | 解引用已失效指针 |
| R0011 | runtime | invalid memory block access | 无效内存块访问 |
| R0012 | runtime | file operation failed | 文件操作失败 |
| R0013 | runtime | network request failed | 网络请求失败 |
| R0014 | runtime | JSON conversion failed | JSON 转换失败 |
| R0015 | runtime | Base64 decoding failed | Base64 解码失败 |
| R0016 | runtime | Python bridge error | Python 桥接错误 |
| R0017 | runtime | thread failed | 线程失败 |
| E0901 | error | macro expansion failed | 宏展开失败 |
| E0910 | error | invalid inner attribute | 内部属性无效 |
| E1201 | error | package or version not found | 找不到包或版本 |
| E1202 | error | cannot fetch package or registry | 无法获取包或注册表 |
| E1203 | error | invalid package archive | 无效的包归档 |
| E1204 | error | conflicting package requirements | 包版本要求冲突 |
| E1205 | error | circular package dependency | 循环包依赖 |
| E1206 | error | cannot update package environment | 无法更新包环境 |

## 2. Lexical errors (E0xxx)

### E0001 · unexpected character

```larkin
let x = 1 § 2      // § is not part of any Larkin token
```

```larkin
let x = 1 + 2
```

### E0002 · unterminated string literal

```larkin
let s = "not closed
```

```larkin
let s = "closed"
let multi = """two
lines"""
```

### E0003 · invalid escape sequence

```larkin
let s = "a \q b"   // \q is not a valid escape
```

```larkin
let s = "a \n b"
let path = "C:\\temp"
```

### E0004 · invalid character literal

```larkin
let c = 'ab'
```

```larkin
let c = 'a'
let s = "ab"
```

### E0005 · malformed numeric literal

```larkin
let n = 1__000
```

```larkin
let n = 1_000
```

### E0006 · unterminated block comment

```larkin
/* this never ends
let x = 1
```

```larkin
/* this ends */
let x = 1
```

### E0007 · integer literal out of range

```larkin
let n = 9223372036854775808   // 2^63, above Int max
```

```larkin
let n = 9223372036854775807
let f = 9223372036854775808.0
```

### E0008 · invalid unicode escape

```larkin
let s = "\u{110000}"   // above U+10FFFF
```

```larkin
let s = "\u{1F600}"
```

### E0009 · non-ASCII identifier

```larkin
let 数量 = 1
```

```larkin
let count = 1
let label = "数量"
```

## 3. Syntax errors (E1xxx)

### E1001 · expected token

```larkin
fn add(a: Int, b: Int -> Int { a + b }   // missing `)`
```

```larkin
fn add(a: Int, b: Int) -> Int { a + b }
```

### E1002 · unexpected token

```larkin
let x = 1 + + 2
```

```larkin
let x = 1 + 2
```

### E1003 · expected expression

```larkin
let x =
```

```larkin
let x = 0
```

### E1004 · expected type

```larkin
let n: = 1
```

```larkin
let n: Int = 1
```

### E1005 · expected pattern

```larkin
match n {
    => 1,
}
```

```larkin
match n {
    _ => 1,
}
```

### E1006 · expected identifier

```larkin
let = 1
```

```larkin
let x = 1
```

### E1007 · unclosed delimiter

```larkin
fn f(x: Int {
    x
}
```

```larkin
fn f(x: Int) -> Int {
    x
}
```

### E1008 · mismatched closing delimiter

```larkin
let xs = [1, 2)
```

```larkin
let xs = [1, 2]
```

### E1009 · multiple statements on one line need `;`

```larkin
let a = 1 let b = 2
```

```larkin
let a = 1; let b = 2
```

### E1010 · invalid assignment target

```larkin
1 = 2
```

```larkin
let mut x = 1
x = 2
```

### E1011 · expected function body

```larkin
fn answer() -> Int
```

```larkin
fn answer() -> Int { 42 }
```

### E1012 · invalid generic parameter list

```larkin
fn f[T, T](value: T) -> T { value }
```

```larkin
fn f[T, U](a: T, b: U) -> T { a }
```

### E1013 · invalid attribute

```larkin
@1
fn f() -> Void {}
```

```larkin
@inline
fn f() -> Void {}
```

### E1014 · invalid compiler directive

```larkin
#cfg target: "linux"
fn f() -> Void {}
```

```larkin
#cfg(target: "linux")
fn f() -> Void {}
```

### E1015 · keyword used as identifier

```larkin
let match = 1
```

```larkin
let match_result = 1
```

### E1016 · stray `else`

```larkin
fn main() -> Void {
    else {
        println("no")
    }
}
```

```larkin
fn main() -> Void {
    if true {
        println("yes")
    } else {
        println("no")
    }
}
```

## 4. Name resolution errors (E2xxx)

### E2001 · undefined variable

```larkin
fn main() -> Void {
    println(str(count))
}
```

```larkin
fn main() -> Void {
    let count = 0
    println(str(count))
}
```

### E2002 · undefined function

```larkin
fn main() -> Void {
    greet()
}
```

```larkin
fn greet() -> Void { println("hi") }

fn main() -> Void {
    greet()
}
```

### E2003 · undefined type

```larkin
fn main() -> Void {
    let p: Point = nil
}
```

```larkin
struct Point { x: Int }

fn main() -> Void {
    let p = Point { x: 1 }
    println(str(p.x))
}
```

### E2004 · duplicate definition

```larkin
fn helper() -> Int { 1 }
fn helper() -> Int { 2 }
```

```larkin
fn helper() -> Int { 1 }
fn helper_two() -> Int { 2 }
```

### E2005 · assignment to immutable binding

```larkin
fn main() -> Void {
    let count = 0
    count = 1
}
```

```larkin
fn main() -> Void {
    let mut count = 0
    count = 1
}
```

### E2006 · `break` outside of a loop

```larkin
fn main() -> Void {
    break
}
```

```larkin
fn main() -> Void {
    while true {
        break
    }
}
```

### E2007 · `continue` outside of a loop

```larkin
fn main() -> Void {
    continue
}
```

```larkin
fn main() -> Void {
    for i in 0..3 {
        continue
    }
}
```

### E2008 · `return` outside of a function

**Reserved — not reachable in v0.1.** All functions have bodies and the grammar
has no module-level statements, so a top-level `return` is rejected by the parser
as a syntax error (**E1002**/**E1001**) before this semantic check could run. The
code is kept for a future scripting mode; the correct fix for the sample below is
to put the statement in a function.

```larkin
// NOT a trigger in v0.1: this is a parse error (E1001/E1002), not E2008
return 1
```

```larkin
fn answer() -> Int {
    return 1
}
```

### E2009 · unknown field

```larkin
struct Point { x: Int, y: Int }

fn main() -> Void {
    let p = Point { x: 1, y: 2 }
    println(str(p.z))
}
```

```larkin
struct Point { x: Int, y: Int }

fn main() -> Void {
    let p = Point { x: 1, y: 2 }
    println(str(p.x))
}
```

### E2010 · missing struct field

```larkin
let p = Point { x: 1 }
```

```larkin
let p = Point { x: 1, y: 2 }
```

### E2011 · duplicate struct field

```larkin
let p = Point { x: 1, x: 2 }
```

```larkin
let p = Point { x: 1, y: 2 }
```

### E2012 · unknown enum variant

```larkin
enum Color { Red, Green }

fn main() -> Void {
    let c = Color::Blue
}
```

```larkin
enum Color { Red, Green, Blue }

fn main() -> Void {
    let c = Color::Blue
}
```

### E2013 · private item

The item exists in the imported module but is not exported. Both import forms
report this code: `import { hidden } from util::helpers` and
`import util::helpers::hidden`.

```larkin
// src/util/helpers.lk
fn hidden() -> Int { 1 }

// src/main.lk
import { hidden } from util::helpers
```

```larkin
// src/util/helpers.lk
export fn hidden() -> Int { 1 }
```

### E2014 · duplicate parameter

```larkin
fn add(a: Int, a: Int) -> Int { a }
```

```larkin
fn add(a: Int, b: Int) -> Int { a + b }
```

### E2015 · unresolved method

```larkin
struct Point { x: Int }

fn main() -> Void {
    let p = Point { x: 1 }
    println(str(p.sum()))
}
```

```larkin
struct Point { x: Int }

impl Point {
    fn sum(self) -> Int { self.x }
}

fn main() -> Void {
    let p = Point { x: 1 }
    println(str(p.sum()))
}
```

### E2016 · missing `fn main()`

```larkin
fn helper() -> Int { 1 }
```

```larkin
fn helper() -> Int { 1 }

fn main() -> Void {
    println(str(helper()))
}
```

### E2017 · `self` used outside a method

```larkin
fn total() -> Int {
    self.x
}
```

```larkin
struct Point { x: Int, y: Int }

fn total(p: Point) -> Int {
    p.x + p.y
}
```

### E2019 · `guard` else block must exit

```larkin
fn describe(n: Int) -> Str {
    guard n > 0 else {
        println("not positive")    // falls through: E2019
    }
    "positive"
}
```

```larkin
fn describe(n: Int) -> Str {
    guard n > 0 else {
        return "not positive"
    }
    "positive"
}
```

The `else` block may also end in `raise`, `break` or `continue`, or in an
`if`/`match` whose every branch exits.

### E2020 · `defer` body cannot use `return` / `break` / `continue`

```larkin
fn work() -> Int {
    defer {
        return 0    // E2020: defer body cannot use `return`
    }
    1
}
```

```larkin
fn work() -> Int {
    defer { println("cleanup") }
    1
}
```

Calling functions and `raise` are allowed inside a `defer` body; only control
transfer out of the block is rejected. The `{keyword}` in the message is
`return`, `break` or `continue`.

### E2021 · instance method called through the class

`Class::fn(...)` is legal only when the method body does not reference `self`
or `super` and the method is not `init`. Calling an instance method or the
constructor through the class is rejected:

```larkin
class Counter {
    let n: Int
    fn init(n: Int) -> Void { self.n = n }
    fn bump() -> Void { self.n = self.n + 1 }
    fn kind() -> Str { "counter" }     // no self/super: static call is legal
}

fn main() -> Void {
    let c = Counter(1)
    c.bump()                           // instance call
    println(Counter::kind())           // static call through the class
    Counter::bump()                    // E2021: `Counter::bump` uses `self`
}
```

```larkin
class Counter {
    let n: Int
    fn init(n: Int) -> Void { self.n = n }
    fn bump() -> Void { self.n = self.n + 1 }
    fn kind() -> Str { "counter" }
}

fn main() -> Void {
    let c = Counter(1)
    c.bump()
    println(Counter::kind())
}
```

Methods that never mention `self`/`super` can be called on an instance
(`c.kind()`) or through the class (`Counter::kind()`), including inherited
static calls through a subclass (`class Sub(Counter)` → `Sub::kind()`). The
diagnostic names the class and the method.

### E2022 · `together` requires at least two `share` contributions

```larkin
fn main() -> Void {
    let only = together {
        share 1 + 1    // E2022: together requires at least two `share` contributions
    }
}
```

```larkin
fn main() -> Void {
    let (a, b) = together {
        share 1 + 1
        share 2 + 2
    }
    println(str(a + b))    // 6
}
```

Each `share` contributes one value, in source order, and the `together`
expression returns them as a tuple. Zero or one `share` has no tuple to form;
for a single value, write the expression directly (or use a block).

### E2023 · `share` outside or nested inside `together`

```larkin
fn main() -> Void {
    let x = share 1    // E2023: share outside a `together` block
}
```

```larkin
fn main() -> Void {
    let (a, b) = together {
        if true {
            share 1    // E2023: not a direct statement of the `together` block
        }
        share 2
    }
}
```

```larkin
fn main() -> Void {
    let (a, b) = together {
        share if true { 1 } else { 0 }    // conditional value in the expression
        share 2
    }
    println(str(a + b))
}
```

`share` is only valid as a direct statement of a `together` block. Using it
outside any `together`, or nesting it inside another block (`if`, loop, function
body) inside a `together`, is rejected; put the condition in the shared
expression instead.

### E2024 · team used as a value

```larkin
team Greeter {
    fn greet() -> Str { "hi" }
}

fn main() -> Void {
    let g = Greeter()    // E2024: `Greeter` is a team and cannot be used as a value
}
```

```larkin
team Greeter {
    fn greet() -> Str { "hi" }
}

export team Helpers {
    fn twice(n: Int) -> Int { n * 2 }
}

fn main() -> Void {
    println(Greeter::greet())          // hi
    println(str(Helpers::twice(21)))   // 42
}
```

A `team` is a static function namespace, not a type or a value: `Team(...)`,
assigning it, passing it as an argument or using it in a type position is
**E2024**. Team functions take no receiver, so a team function that uses `self`
is not callable (**E2021**). `export team` exports the namespace like an
exported class or function.

## 5. Type errors (E3xxx)

### E3001 · type mismatch

```larkin
let count: Int = "three"
```

```larkin
let count: Int = 3
```

### E3002 · no implicit numeric conversion

```larkin
let f: Float = 1
```

```larkin
let f: Float = 1 as Float
```

### E3003 · unsupported operator

```larkin
let n = "a" - "b"
```

```larkin
let n = 1 - 2
```

### E3004 · condition must be `Bool`

```larkin
if 1 {
    println("yes")
}
```

```larkin
if 1 > 0 {
    println("yes")
}
```

### E3005 · wrong number of arguments

```larkin
fn add(a: Int, b: Int) -> Int { a + b }

fn main() -> Void {
    println(str(add(1)))
}
```

```larkin
fn add(a: Int, b: Int) -> Int { a + b }

fn main() -> Void {
    println(str(add(1, 2)))
}
```

### E3006 · argument type mismatch

```larkin
fn add(a: Int, b: Int) -> Int { a + b }

fn main() -> Void {
    println(str(add(1, "two")))
}
```

```larkin
fn add(a: Int, b: Int) -> Int { a + b }

fn main() -> Void {
    println(str(add(1, 2)))
}
```

### E3007 · not callable

```larkin
fn main() -> Void {
    let x = 1
    x()
}
```

```larkin
fn one() -> Int { 1 }

fn main() -> Void {
    let x = one()
    println(str(x))
}
```

### E3008 · not indexable

```larkin
fn main() -> Void {
    let n: Int = 1
    println(str(n[0]))
}
```

```larkin
fn main() -> Void {
    let xs = [1, 2, 3]
    println(str(xs[0]))
}
```

### E3009 · index must be `Int`

```larkin
let xs = [1, 2, 3]
let first = xs["0"]
```

```larkin
let xs = [1, 2, 3]
let first = xs[0]
```

### E3010 · `if` branch type mismatch

```larkin
let label = if true { 1 } else { "one" }
```

```larkin
let label = if true { "one" } else { "zero" }
```

### E3011 · match-arm type mismatch

```larkin
let text = match n {
    0 => "zero",
    _ => 1,
}
```

```larkin
let text = match n {
    0 => "zero",
    _ => "many",
}
```

### E3012 · non-exhaustive match

```larkin
let text = match true {
    false => "no",
}
```

```larkin
let text = match true {
    false => "no",
    true => "yes",
}
```

### E3013 · type annotation required

```larkin
fn make[T]() -> T {
    panic("no default")
}

fn main() -> Void {
    let value = make()
}
```

```larkin
fn make[T]() -> T {
    panic("no default")
}

fn main() -> Void {
    let value: Int = make()
}
```

### E3014 · reassignment type mismatch

```larkin
fn main() -> Void {
    let mut x = 1
    x = "one"
}
```

```larkin
fn main() -> Void {
    let mut x = 1
    x = 2
}
```

### E3015 · return type mismatch

```larkin
fn answer() -> Int {
    "forty-two"
}
```

```larkin
fn answer() -> Int {
    42
}
```

### E3016 · wrong number of generic arguments

```larkin
struct Pair[A, B] { first: A, second: B }

fn main() -> Void {
    let p: Pair[Int] = nil
}
```

```larkin
struct Pair[A, B] { first: A, second: B }

fn main() -> Void {
    let p: Pair[Int, Str]? = nil
}
```

### E3017 · `nil` requires an optional type

```larkin
let x: Int = nil
```

```larkin
let x: Int? = nil
```

### E3018 · unwrap of a non-optional

```larkin
fn main() -> Void {
    let x = 1
    println(str(x!))
}
```

```larkin
fn main() -> Void {
    let x: Int? = 1
    println(str(x!))
}
```

### E3019 · trait method not implemented

```larkin
trait Shape {
    fn area(self) -> Int
}

struct Square { side: Int }

impl Shape for Square {
    // `area` missing
}
```

```larkin
trait Shape {
    fn area(self) -> Int
}

struct Square { side: Int }

impl Shape for Square {
    fn area(self) -> Int { self.side * self.side }
}
```

### E3020 · trait used as a type

```larkin
trait Shape {
    fn area(self) -> Int
}

fn total(s: Shape) -> Int { s.area() }
```

```larkin
trait Shape {
    fn area(self) -> Int
}

struct Square { side: Int }

fn total(s: Square) -> Int { s.area() }
```

### E3021 · `{name}` is not a struct

```larkin
fn main() -> Void {
    let x = Int { value: 1 }
}
```

```larkin
struct Box { value: Int }

fn main() -> Void {
    let x = Box { value: 1 }
}
```

### E3022 · invalid cast

```larkin
let n = "42" as Int
```

```larkin
let n = 42
let truncated = 42.9 as Int
```

### E3023 · empty array literal needs a type annotation

```larkin
let items = []
```

```larkin
let items: [Int] = []
```

### E3024 · pattern type mismatch

```larkin
let n = 1
let text = match n {
    "one" => "a string arm",
    _ => "other",
}
```

```larkin
let n = 1
let text = match n {
    1 => "one",
    _ => "other",
}
```

Destructuring patterns are checked the same way — a tuple pattern must match the
tuple's arity and element types, and a struct pattern must name the subject's
struct:

```larkin
let pair: (Int, Str) = (1, "one")
let (a, b, c) = pair    // E3024: tuple pattern arity does not match
```

```larkin
let pair: (Int, Str) = (1, "one")
let (a, b) = pair
```

### E3025 · cannot implement a trait for a foreign type

```larkin
// in a module that does not declare `Int`
impl Shape for Int {
    fn area(self) -> Int { 0 }
}
```

```larkin
// in the module that declares the type
struct Square { side: Int }

impl Shape for Square {
    fn area(self) -> Int { self.side * self.side }
}
```

### E3026 · missing return value

```larkin
fn answer() -> Int {
    42;
}
```

```larkin
fn answer() -> Int {
    42
}
```

### E3027 · unsupported feature

```larkin
fn identity[T](x: T) -> T { x }
let g = identity          // uninstantiated generic function value
```

```larkin
fn identity[T](x: T) -> T { x }
let value = identity::<Int>(1)
```

Trait bounds (`[T: Show]`) and `where` clauses are implemented in
0.2.5-PreRelease1 (see §13); a missing implementation reports E3030 instead.

### E3028 · runtime type test is not supported for this type

`Char`, `Long`, `Void`, generic type parameters, subcategory types, function
types and pointer types cannot be tested with `is`/`as?`:

```larkin
let value: Any = 'a'
println(str(value is Char))    // E3028: Char has no runtime test
```

```larkin
let value: Any = 'a'
println(str(value is Int))     // true: Char shares the integer representation
```

An `as?` target may not be an optional type:

```larkin
let value: Any = 1
let n = value as? Int?    // E3028: as? cannot target an optional
```

```larkin
let value: Any = 1
let n = value as? Int
```

### E3029 · tuple index is out of range

```larkin
let pair: (Int, Str) = (1, "one")
println(str(pair.2))    // E3029: index 2 out of range for (Int, Str)
```

```larkin
let pair: (Int, Str) = (1, "one")
println(str(pair.0))
println(pair.1)
```

A non-numeric field on a tuple is still **E2009**; only numeric fields beyond
the tuple's arity produce `E3029`.

### E4001 · mutable borrow conflicts with an active borrow

```larkin
fn main() -> Void {
    mut x = 1
    let a = &x
    let b = &mut x    // E4001
}
```

```larkin
fn main() -> Void {
    mut x = 1
    {
        let a = &x
        println(str(*a))
    }
    let b = &mut x
    *b = 2
}
```

### E4002 · shared borrow of a mutably borrowed value

```larkin
fn main() -> Void {
    mut x = 1
    let a = &mut x
    let b = &x        // E4002
}
```

```larkin
fn main() -> Void {
    mut x = 1
    {
        let a = &mut x
        *a = 2
    }
    let b = &x
    println(str(*b))
}
```

### E4003 · use of a borrowed binding

```larkin
fn main() -> Void {
    mut x = 1
    let p = &mut x
    println(str(x))   // E4003
}
```

```larkin
fn main() -> Void {
    mut x = 1
    let p = &mut x
    *p = 2
    println(str(*p))
}
```

Borrows end at the closing brace of the block where they were created; no
lifetime annotations are needed.

### E4004 · borrowed value does not live long enough

```larkin
fn borrow() -> &Int {
    mut x = 1
    return &x         // E4004
}
```

```larkin
fn borrow() -> Int {
    mut x = 1
    return x
}
```

### E4005 · mutable borrow of an immutable binding

```larkin
fn main() -> Void {
    let x = 1
    let p = &mut x    // E4005
}
```

```larkin
fn main() -> Void {
    mut x = 1
    let p = &mut x
    *p = 2
}
```

### E4006 · use after move

```larkin
fn main() -> Void {
    let x = 1
    let y = move x
    println(str(x))   // E4006
}
```

```larkin
fn main() -> Void {
    let x = 1
    let y = move x
    println(str(y))
}
```

Ownership is a static rule: `move` does not change the VM's value semantics,
but the original name cannot be read, written, borrowed or moved again until a
new `let` rebinds it.

## 6. Module errors (E5xxx)

### E5001 · module not found

```larkin
import util::nosuch
```

```larkin
// requires src/util/math.lk
import util::math
```

### E5002 · imported name not found

```larkin
import { helper } from util::math
```

```larkin
import { abs } from util::math
```

### E5003 · duplicate import

```larkin
import util::math
import util::math
```

```larkin
import util::math
```

### E5004 · circular import

```text
src/main.lk      import util::a
src/util/a.lk    import util::b
src/util/b.lk    import util::a      // cycle
```

```text
src/main.lk        import util::model, util::a
src/util/model.lk  (imports neither a nor b)
src/util/a.lk      import util::model
src/util/b.lk      import util::model
```

### E5005 · invalid module path

**Reserved — not reachable in v0.1.** Import paths are identifier sequences and
are validated by the parser, so `import ::util` is rejected as a parse error
(**E1002**), not as E5005. The code is reserved for a future path-based import
form; module paths written today must be relative `a::b` identifier chains.

```larkin
// NOT a trigger in v0.1: this is a parse error (E1002)
import ::util
```

```larkin
import util::math
```

### E5006 · ambiguous import

**Reserved — not reachable in v0.1.** Every import is module-qualified, so two
imports cannot bind the same unqualified name the way the code describes;
duplicate local import names are reported as **E5003** instead. The code is kept
for a future unqualified or glob-like import form.

```text
// not reachable in v0.1: imports are module-qualified
// a duplicated local name is diagnosed as E5003, not E5006
```

```larkin
import a::value as a_value
import b::value as b_value

fn main() -> Void {
    println(str(a_value))
}
```

### E5007 · cannot import private item

**Reserved — not reachable in v0.1; private imports are diagnosed as E2013.** Importing an item that is
not exported is currently reported as **E2013** (`<name>` is private), for both
`import { hidden } from util::helpers` and `import util::helpers::hidden`.
E5007 is kept for a future, more specific diagnostic and is not emitted by the
v0.1 compiler.

```larkin
// reports E2013, not E5007
import { hidden } from util::helpers
```

```larkin
// src/util/helpers.lk
export fn hidden() -> Int { 1 }
```

## 7. Configuration and cache errors (E06xx)

### E0601 · `project.yml` not found

```text
$ larkin build /tmp/not-a-project
error[E0601]: `project.yml` not found at `/tmp/not-a-project`
```

```text
$ larkin build /path/to/project     # contains project.yml
```

### E0602 · config type mismatch

```yaml
incremental:
  enabled: "yes"      # string, but a boolean is required
```

```yaml
incremental:
  enabled: true
```

### E0603 · config value invalid

```yaml
compiler:
  target: wasm
```

```yaml
compiler:
  target: vm
```

### E0604 · entry file missing

```yaml
entry: src/app.lk     # file does not exist
```

```yaml
entry: src/main.lk
```

### E0605 · invalid output path

```yaml
output: .             # an existing directory, not a file path
```

```yaml
output: build/my-app
```

### E0610 · cache lock timeout

```text
# another larkin process holds .larkin-cache/lock
$ larkin build
error[E0610]: Cache lock timeout after 5000 ms (held by PID 4242)
```

```yaml
incremental:
  lock_timeout_ms: 20000   # wait longer on a slow machine
```

### E0611 · YAML syntax error

```yaml
incremental:
	enabled: true         # tab indentation
```

```yaml
incremental:
  enabled: true
```

## 8. Warnings (W0xxx / W06xx)

### W0001 · unused variable

```larkin
fn main() -> Void {
    let unused = 1
    println("done")
}
```

```larkin
fn main() -> Void {
    let _unused = 1
    println("done")
}
```

### W0002 · unused import

```larkin
// src/main.lk
import { visible } from util::helpers

fn main() -> Void {
    println("done")
}
```

```larkin
// src/main.lk
import { visible } from util::helpers

fn main() -> Void {
    println(str(visible()))
}
```

### W0003 · unreachable code

```larkin
fn f() -> Int {
    return 1
    println("never")
}
```

```larkin
fn f() -> Int {
    println("reachable")
    1
}
```

### W0004 · unnecessary `mut`

```larkin
fn main() -> Void {
    let mut total = 0
    println(str(total))
}
```

```larkin
fn main() -> Void {
    let total = 0
    println(str(total))
}
```

### W0005 · shadowed variable

```larkin
fn main() -> Void {
    let x = 1
    let x = 2
    println(str(x))
}
```

```larkin
fn main() -> Void {
    let mut x = 1
    x = 2
    println(str(x))
}
```

### W0006 · deprecated item

```larkin
@deprecated("use compute_total instead")
fn total() -> Int { 0 }

fn main() -> Void {
    println(str(total()))
}
```

```larkin
fn compute_total() -> Int { 0 }

fn main() -> Void {
    println(str(compute_total()))
}
```

### W0007 · unused private function

```larkin
fn helper() -> Int { 1 }

fn main() -> Void {
    println("done")
}
```

```larkin
fn main() -> Void {
    println("done")
}
```

### W0008 · unused parameter

```larkin
fn on_event(event: Int) -> Void {
    println("event")
}
```

```larkin
fn on_event(_event: Int) -> Void {
    println("event")
}
```

### W0601 · unknown project.yml field

```yaml
comppiler:        # typo: the field is ignored
  optimization: 2
```

```yaml
compiler:
  optimization: 2
```

### W0602 · unknown attribute

```larkin
@fastest
fn f() -> Int { 1 }
```

```larkin
@inline
fn f() -> Int { 1 }
```

### W0603 · unknown compiler directive

```larkin
#feature(experimental: true)
fn f() -> Void {}
```

```larkin
#cfg(target: "linux")
fn f() -> Void {}
```

### W0610 · stale lock removed

```text
.larkin-cache/lock contains {"pid": 4242, ...}; process 4242 is gone
[larkin] removed stale cache lock left by PID 4242
```

```text
# an abandoned/truncated lock file (crash during creation) is also cleaned up
# after a short grace period; no action is needed
```

### W0611 · corrupted cache entry

```text
objects/<key>.json is truncated and cannot be decoded
warning[W0611]: corrupted cache entry `.larkin-cache/objects/<key>.json`; recompiling
```

```text
# no action needed; to rebuild everything from scratch:
rm -rf .larkin-cache
```

### W0612 · cache version mismatch

```text
manifest.json was written by a different cache format version
warning[W0612]: cache format mismatch; rebuilding from scratch
```

```text
# no action needed; keep the compiler version stable to avoid the warning
```

## 9. Runtime errors (R0xxx)

Runtime errors print the diagnostic plus a stack trace and exit with code `1`.

### R0001 · unwrapped `nil` optional

```larkin
fn main() -> Void {
    let maybe: Int? = nil
    println(str(maybe!))
}
```

```larkin
fn main() -> Void {
    let maybe: Int? = nil
    let value = match maybe {
        nil => 0,
        n => n,
    }
    println(str(value))
}
```

### R0002 · index out of bounds

```larkin
fn main() -> Void {
    let xs = [1, 2, 3]
    println(str(xs[3]))
}
```

```larkin
fn main() -> Void {
    let xs = [1, 2, 3]
    if 3 < len(xs) {
        println(str(xs[3]))
    }
}
```

### R0003 · division by zero

```larkin
fn main() -> Void {
    let n = 0
    println(str(10 / n))
}
```

```larkin
fn main() -> Void {
    let n = 0
    if n != 0 {
        println(str(10 / n))
    }
}
```

### R0004 · stack overflow

```larkin
fn down(n: Int) -> Int {
    down(n + 1)      // no base case
}

fn main() -> Void {
    println(str(down(0)))
}
```

```larkin
fn down(n: Int) -> Int {
    if n <= 0 { 0 } else { down(n - 1) }
}

fn main() -> Void {
    println(str(down(5)))
}
```

### R0005 · assertion failed

```larkin
fn main() -> Void {
    assert(2 + 2 == 5, "arithmetic is broken")
}
```

```larkin
fn main() -> Void {
    assert(2 + 2 == 4, "arithmetic works")
}
```

### R0006 · panic

```larkin
fn main() -> Void {
    panic("reached an unreachable state")
}
```

```larkin
fn main() -> Void {
    println("handled the error instead")
}
```

### R0007 · invalid slice bounds

```larkin
fn main() -> Void {
    let xs = [1, 2, 3]
    println(str(xs[2..1]))
}
```

```larkin
fn main() -> Void {
    let xs = [1, 2, 3]
    println(str(xs[1..2]))
}
```

### R0008 · dynamic type error

```text
dynamic type error: expected Int, got Str
```

```text
# rebuild without the incremental cache; if it persists, report it with the
# printed stack trace — the type checker should have prevented this
```

## 10. Phase 2 diagnostics (headers, subcategories, imports, lazy)

### E0201 · no entry function (test file)

```larkin
#let ~:head_define::test = <True>

fn helper() -> Void {
}
```

```text
# run the tests instead of running the file as a program
./bin/larkin test path/to/file.lk
```

### E0501 · circular import

`main.lk` imports `a`, `a` imports `b`, and `b` imports `a`:

```larkin
import a
```

```larkin
# move the declarations both modules need into a third module
import shared
```

### E0502 · module not found

```larkin
import nope::missing
```

```larkin
# create the file the path points at
import util::math
```

### E0503 · import is not exported

```larkin
import { helper } from util::math
```

```larkin
# export the declaration in util/math.lk
export fn helper(n: Int) -> Int { n + 1 }
```

### E0504 · conflicting import name

```larkin
import { abs } from util::math
import { abs } from util::float
```

```larkin
import { abs } from util::math
import { abs as float_abs } from util::float
```

### E0701 · malformed header definition

```larkin
#let broken
```

```larkin
#let ~:head_define::test = <True>
```

### E0702 · invalid header value

```larkin
#let ~:head_define::test = <1>
```

```larkin
#let ~:head_define::test = <True>
```

### E0710 · undeclared type subcategory

```larkin
let item: Foo::Bar = Foo { value: 1 } as Foo::Bar
```

```larkin
struct Foo { value: Int }
impl Foo::Bar { }
let item: Foo::Bar = Foo { value: 1 } as Foo::Bar
```

### E0711 · illegal implicit subcategory conversion

```larkin
let plain: Int = 1
let signed: Int::Signed = plain
```

```larkin
let plain: Int = 1
let signed: Int::Signed = plain as Int::Signed
```

### E0801 · lazy initialization cycle

```larkin
lazy let a = b
lazy let b = a
```

```larkin
lazy let a = 1
lazy let b = a
```

### E0802 · unsupported `lazy` target

```larkin
lazy struct Foo { value: Int }
```

```larkin
lazy let table = compute_table()
```

### W0701 · duplicate header definition

```larkin
#let ~:head_define::test = <False>
#let ~:head_define::test = <True>
```

```larkin
#let ~:head_define::test = <True>
```

### W0702 · unrecognized header key

```larkin
#let ~:head_define::tset = <True>
```

```larkin
#let ~:head_define::test = <True>
```

## 11. Package manager errors (E12xx)

`E1201`–`E1206` are reported by `lmm` and by the automatic package installation
that runs before `build`, `run`, `check`, `test`, `debug`, `lko` and `nestle`.
The package manager is documented in [lmm.md](lmm.md).

### E1201 · package or version not found

The requirement names a package or version that the registry's `index.json`
does not list:

```yaml
packages:
  mathx: "9.9.9"      # the registry only lists 1.0.0
```

```bash
lmm info mathx        # shows the available versions
```

```yaml
packages:
  mathx: "1.0.0"      # pin a version that exists
```

The title names the package and the requested requirement (`Package `mathx`
(9.9.9) not found`), and the explanation names the registry that was searched.
A misspelled package name produces the same code; `lmm search` lists what the
registry offers.

### E1202 · cannot fetch package or registry

The registry or archive could not be fetched, read or trusted: an HTTP/network
failure, an invalid `index.json`, a missing archive file, or a SHA-256 mismatch
between the downloaded `.lm` and its index entry:

```text
$ lmm install --registry file:///tmp/does-not-exist
error[E1202]: Cannot fetch `mathx`: cannot fetch registry index: ...
```

```bash
lmm install --registry file:///tmp/larkin-registry
```

The title includes the package name and the reason; the explanation names the
source registry. The local registry directory must contain `index.json` and the
`packages/<name>/<name>-<version>.lm` files it references. For the GitHub
registry, check the URL and network connection. Nothing is installed for the
failed package.

### E1203 · cannot use package (invalid archive or publish conflict)

The package could not be used. This covers invalid archives and manifests — a
corrupt or non-ZIP file, a missing or malformed manifest, an invalid
name/version/format, an unsafe entry (such as `..` or an absolute path), an
unexpected archive entry, or a dependency that is not an exact version or
`*`/`latest` (for example a `{path: ...}` or `{git: ...}` source dependency in a
manifest) — a package project that cannot be packed (no `src/*.lk`, path/git
`dependencies:` entries, unwritable output), and **publishing conflicts**: the
version is already present in the registry and overwriting it was refused:

```text
$ lmm pack ../broken-package
error[E1203]: Cannot use package `../broken-package`: ... unsafe entry ...
```

```bash
lmm pack path/to/mathx -o mathx-1.0.0.lm
```

A publish of an already-published version reports the same code with the
publish conflict as the reason:

```text
$ lmm publish path/to/mathx
error[E1203]: Cannot use package `.../mathx-1.0.0.lm`: mathx@1.0.0 is already published in this registry (use --force to overwrite)
```

Bump the version in `project.yml` and repack/republish, or overwrite the
existing version in a local registry with `--force`:

```bash
lmm publish path/to/mathx --force    # overwrite an existing version (local registry)
```

Rebuild with `lmm pack` from a clean package source tree; see
[lmm.md](lmm.md#5-the-lm-package-format) for the allowed layout and manifest
fields.

### E1204 · conflicting package requirements

Two packages, or the project and a package, require different versions of the
same dependency and no single version satisfies both. For example, the project
pins `mathx 1.0.0` while `textkit 2.0.0` declares a dependency on `mathx 2.0.0`:

```yaml
packages:
  mathx: "1.0.0"
  textkit: "2.0.0"    # textkit 2.0.0 requires mathx 2.0.0
```

```yaml
packages:
  mathx: "2.0.0"      # satisfy both dependents
  textkit: "2.0.0"
```

Requirements cannot be merged: lmm resolves exact versions and `*`/`latest`
only, so the conflict is reported with the package name, the requirement and the
version already selected.

### E1205 · circular package dependency

Packages depend on each other in a cycle, so no installation order exists. For
example `mathx 1.0.0` depends on `textkit 2.0.0` and `textkit 2.0.0` depends on
`mathx 1.0.0`:

```text
$ lmm install
error[E1205]: Circular package dependency: mathx 1.0.0 -> textkit 2.0.0 -> mathx 1.0.0
```

Remove one dependency edge, repack the package and republish it:

```bash
lmm pack path/to/textkit -o textkit-2.0.1.lm    # after dropping its mathx dependency
```

The chain shows the dependency path that closes the cycle; the cycle is rejected
before anything is installed.

### E1206 · cannot update package environment

`lmm` could not update `.larkin-venv` or its state: the environment directory or
a file could not be created, written or removed, a lock file could not be
written, a download/archive path could not be persisted, or waiting for the
environment lock timed out:

```text
$ lmm install
error[E1206]: Cannot update `/path/to/project/.larkin-venv/lock`: timed out waiting for the environment lock after 20s
```

```bash
lmm install --venv /tmp/larkin-venv     # a writable environment directory
```

The title includes the path and the reason. Check that the path is writable and
not read-only; if another `lmm` process is not running, remove a stale lock and
retry. The project's own files are never modified by a failed install.

## 12. VirtualASM library codes (`VASM1xx` / `VASM2xx`)

VirtualASM — the embedded virtual assembly used by the `vas` extension package
and the FakeOS demo — has its own error codes, `VASM101`–`VASM105` (assembly)
and `VASM201`–`VASM212` (runtime), all with messages beginning `line N: `. They
are **library** codes of the VirtualASM subsystem, not compiler diagnostics, so
they are not part of the 155-code `E`/`W`/`R` catalog above and are not emitted
by the parser, checker or bytecode VM. From Larkin they surface as catchable
`CustomError(E, "VASMxxx", "line N: ...")` values; from Python as
`larkin.vas.VasError`. The complete reference is
[vas/errors.md](vas/errors.md).

## 13. Pre-release 1 diagnostics (E3030–E3032)

The 0.2.5-PreRelease1 language extensions add three bilingual codes; the
catalog grows from 149 to 152 codes.

### E3030 — Trait bound not satisfied

Trigger: calling a generic function whose `[T: Show]` or `where` bound is not
implemented by the substituted type argument.

```larkin
trait Show { fn show(self) -> Str }
fn display[T: Show](x: T) -> Str { str(x) }
fn main() -> Void { print(display(3)) }   // E3030: Int must implement Show
```

Fix: add `impl Show for Foo { ... }` and call `display(Foo { ... })`, or remove
the bound. Associated-type bounds (`U::Output: Debug`) are parsed and exported
in the interface but are not checked yet (specification clause 19.3).

### E3031 — compile-time constant expression required

Trigger: a `const` initializer or a default argument value that calls a
function, reads another binding or uses a block. Only literals and unary
operators on literals are allowed; the constant value is stored in the module
interface so importing modules can supply omitted arguments.

```larkin
const X: Int = 1 + 1                                // E3031
fn f(x: Int, y: Int = 1 + 1) -> Int { x + y }      // E3031
const MAX: Int = 1024                               // OK
fn g(x: Int, y: Int = 10) -> Int { x + y }         // OK
```

Fix: write a literal, or declare `static` / `let` for computed values.

### E3032 — mutable static requires a `&mut` borrow

Trigger: assigning through the plain name of a `static mut` binding.

```larkin
static mut COUNTER: Int = 0
fn main() -> Void { COUNTER = 5 }   // E3032
```

Fix: take an exclusive borrow and write through the pointer:

```larkin
let p = &mut COUNTER
*p = 5
```

The existing borrow-conflict codes `E4001`–`E4006` apply to the pointer.

## 14. Pre-release 2 diagnostics (E3033–E3034, R0018)

The 0.2.5-PreRelease2 instant-programming batch adds two compile-time codes
and one runtime code; the catalog grows from 152 to 155 codes.

### E3033 — prefix `++` / `--` requires an assignable target

Trigger: applying `++` or `--` to something that is not a place expression.

```larkin
fn main() -> Void { ++1 }   // E3033
```

The operators desugar to `i = i + 1` / `i = i - 1`, so the operand must be a
local binding, an index or a field. Postfix `i++` is intentionally absent;
assigning to an immutable binding reports `E2005` instead.

Fix: declare a mutable binding and apply the operator to it:

```larkin
mut i = 0
++i
```

### E3034 — a contract clause may only contain condition expressions

Trigger: a `pre { ... }` or `post { ... }` clause containing a declaration or
another non-expression statement.

```larkin
fn f(x: Int) -> Int pre { let y = 1 } { x }   // E3034
```

Fix: put the computation in the function body and keep one boolean condition
per line in the clause:

```larkin
fn f(x: Int) -> Int pre { x > 0 } post { result > 0 } { x }
```

### R0018 — contract violated

Trigger: a `pre`, `post` or `contract_assert` condition evaluated to false
while enforcement was active. The runtime label identifies the clause
(`contract_assert`, `pre:f` or `post:f`).

```larkin
fn main() -> Void { contract_assert 1 > 2 }   // R0018
```

Fix: make the condition hold, or select a different level with
`--contract-level ignore|observe|enforce`. In `observe` mode violations are
recorded but execution continues; in `ignore` mode no assertion code is
emitted. The level also participates in the incremental cache key.
