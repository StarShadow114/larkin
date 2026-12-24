# 诊断码参考

这里列出 Larkin 能产生的全部诊断。每个错误码的 `title`、`explain`、`help` 文本位于
`messages/en.yml` 与 `messages/zh.yml`；CI 脚本 `ci/check-messages.py` 会校验两个表覆盖
完全相同的错误码。

**如何阅读本章**

* 表格列出每个错误码、严重级别，以及英文与中文的一行摘要。
* 每个错误码随后给出一个**触发**片段与**修复**后的片段。标注为 `error` / `warning` /
  `runtime` 的片段在编译（`R…` 则在运行）时能复现该诊断；配置片段为 YAML；缓存片段描述
  缓存状态。
* `E4xxx` 是 **0.2.4 的借用/所有权检查器**：`&x` / `&mut x` 借用、由作用域推断的
  生命周期、`move` 所有权转移与受管理的安全指针（`&T`、`*p`）。原始指针转换与手动
  内存管理仍未实现。
* 错误码永远不会被删除；少数错误码是为计划中的功能保留的，并标注为在 v0.1 中无法触发。
  这类错误码保留在目录表格中，并如实说明，而不是给出一个实际会产生其他诊断的触发片段。

## 1. 完整错误码表

| 错误码 | 严重级别 | English summary | 中文摘要 |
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
| R0016 | runtime | Python 桥接错误 | Python bridge error |
| R0017 | runtime | 线程失败 | thread failed |
| E0901 | error | macro expansion failed | 宏展开失败 |
| E0910 | error | invalid inner attribute | 内部属性无效 |
| E1201 | error | package or version not found | 找不到包或版本 |
| E1202 | error | cannot fetch package or registry | 无法获取包或注册表 |
| E1203 | error | invalid package archive | 无效的包归档 |
| E1204 | error | conflicting package requirements | 包版本要求冲突 |
| E1205 | error | circular package dependency | 循环包依赖 |
| E1206 | error | cannot update package environment | 无法更新包环境 |

## 2. 词法错误（E0xxx）

### E0001 · 无法识别的字符

```larkin
let x = 1 § 2      // § 不属于任何 Larkin 标记
```

```larkin
let x = 1 + 2
```

### E0002 · 字符串字面量未闭合

```larkin
let s = "not closed
```

```larkin
let s = "closed"
let multi = """two
lines"""
```

### E0003 · 无效的转义序列

```larkin
let s = "a \q b"   // \q 不是合法转义
```

```larkin
let s = "a \n b"
let path = "C:\\temp"
```

### E0004 · 无效的字符字面量

```larkin
let c = 'ab'
```

```larkin
let c = 'a'
let s = "ab"
```

### E0005 · 数字字面量格式错误

```larkin
let n = 1__000
```

```larkin
let n = 1_000
```

### E0006 · 块注释未闭合

```larkin
/* this never ends
let x = 1
```

```larkin
/* this ends */
let x = 1
```

### E0007 · 整数字面量超出范围

```larkin
let n = 9223372036854775808   // 2^63，超过 Int 上限
```

```larkin
let n = 9223372036854775807
let f = 9223372036854775808.0
```

### E0008 · 无效的 Unicode 转义

```larkin
let s = "\u{110000}"   // 超过 U+10FFFF
```

```larkin
let s = "\u{1F600}"
```

### E0009 · 标识符包含非 ASCII 字符

```larkin
let 数量 = 1
```

```larkin
let count = 1
let label = "数量"
```

## 3. 语法错误（E1xxx）

### E1001 · 期望某个标记

```larkin
fn add(a: Int, b: Int -> Int { a + b }   // 缺少 `)`
```

```larkin
fn add(a: Int, b: Int) -> Int { a + b }
```

### E1002 · 意外的标记

```larkin
let x = 1 + + 2
```

```larkin
let x = 1 + 2
```

### E1003 · 期望表达式

```larkin
let x =
```

```larkin
let x = 0
```

### E1004 · 期望类型

```larkin
let n: = 1
```

```larkin
let n: Int = 1
```

### E1005 · 期望模式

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

### E1006 · 期望标识符

```larkin
let = 1
```

```larkin
let x = 1
```

### E1007 · 定界符未闭合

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

### E1008 · 结束定界符不匹配

```larkin
let xs = [1, 2)
```

```larkin
let xs = [1, 2]
```

### E1009 · 同一行多条语句需要 `;`

```larkin
let a = 1 let b = 2
```

```larkin
let a = 1; let b = 2
```

### E1010 · 无效的赋值目标

```larkin
1 = 2
```

```larkin
let mut x = 1
x = 2
```

### E1011 · 期望函数体

```larkin
fn answer() -> Int
```

```larkin
fn answer() -> Int { 42 }
```

### E1012 · 无效的泛型参数列表

```larkin
fn f[T, T](value: T) -> T { value }
```

```larkin
fn f[T, U](a: T, b: U) -> T { a }
```

### E1013 · 无效的属性

```larkin
@1
fn f() -> Void {}
```

```larkin
@inline
fn f() -> Void {}
```

### E1014 · 无效的编译器指令

```larkin
#cfg target: "linux"
fn f() -> Void {}
```

```larkin
#cfg(target: "linux")
fn f() -> Void {}
```

### E1015 · 关键字被用作标识符

```larkin
let match = 1
```

```larkin
let match_result = 1
```

### E1016 · 多余的 `else`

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

## 4. 名字解析错误（E2xxx）

### E2001 · 未定义的变量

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

### E2002 · 未定义的函数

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

### E2003 · 未定义的类型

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

### E2004 · 重复定义

```larkin
fn helper() -> Int { 1 }
fn helper() -> Int { 2 }
```

```larkin
fn helper() -> Int { 1 }
fn helper_two() -> Int { 2 }
```

### E2005 · 给不可变绑定赋值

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

### E2006 · `break` 不在循环中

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

### E2007 · `continue` 不在循环中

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

### E2008 · `return` 不在函数中

**已保留——在 v0.1 中无法触发。** 所有函数都有函数体，文法中也没有模块级语句，因此顶层的
`return` 会在该语义检查运行之前就被解析器当作语法错误（**E1001**/**E1002**）拒绝。该错误码
为未来的脚本模式而保留；下面示例的正确修法是把语句放进函数中。

```larkin
// 在 v0.1 中不是触发片段：这是语法错误（E1001/E1002），不是 E2008
return 1
```

```larkin
fn answer() -> Int {
    return 1
}
```

### E2009 · 未知的字段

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

### E2010 · 结构体字面量缺少字段

```larkin
let p = Point { x: 1 }
```

```larkin
let p = Point { x: 1, y: 2 }
```

### E2011 · 结构体字段重复

```larkin
let p = Point { x: 1, x: 2 }
```

```larkin
let p = Point { x: 1, y: 2 }
```

### E2012 · 未知的枚举变体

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

### E2013 · 私有条目

该条目存在于被导入的模块中，但没有导出。两种导入写法都会报告此错误码：
`import { hidden } from util::helpers` 与 `import util::helpers::hidden`。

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

### E2014 · 参数重复

```larkin
fn add(a: Int, a: Int) -> Int { a }
```

```larkin
fn add(a: Int, b: Int) -> Int { a + b }
```

### E2015 · 无法解析方法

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

### E2016 · 缺少 `fn main()`

```larkin
fn helper() -> Int { 1 }
```

```larkin
fn helper() -> Int { 1 }

fn main() -> Void {
    println(str(helper()))
}
```

### E2017 · `self` 用在方法之外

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

### E2019 · `guard` 的 else 块必须退出

```larkin
fn describe(n: Int) -> Str {
    guard n > 0 else {
        println("not positive")    // 能执行到底：E2019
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

`else` 块也可以以 `raise`、`break` 或 `continue` 结束，或以每个分支都会退出的
`if`/`match` 结束。

### E2020 · `defer` 块不能使用 `return` / `break` / `continue`

```larkin
fn work() -> Int {
    defer {
        return 0    // E2020：defer 块不能使用 `return`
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

`defer` 块内允许调用函数与使用 `raise`；只有把控制流移出该块的语句会被拒绝。消息中的
`{keyword}` 是 `return`、`break` 或 `continue`。

### E2021 · 通过类调用实例方法

只有方法体不引用 `self` 或 `super` 且方法不是 `init` 时，`Class::fn(...)` 才合法。通过类
调用实例方法或构造函数会被拒绝：

```larkin
class Counter {
    let n: Int
    fn init(n: Int) -> Void { self.n = n }
    fn bump() -> Void { self.n = self.n + 1 }
    fn kind() -> Str { "counter" }     // 不用 self/super：静态调用合法
}

fn main() -> Void {
    let c = Counter(1)
    c.bump()                           // 实例调用
    println(Counter::kind())           // 通过类静态调用
    Counter::bump()                    // E2021：`Counter::bump` 使用了 `self`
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

完全不提及 `self`/`super` 的方法既可以在实例上调用（`c.kind()`），也可以通过类调用
（`Counter::kind()`），包括通过子类的继承静态调用（`class Sub(Counter)` → `Sub::kind()`）。
诊断会给出类名与方法名。

### E2022 · `together` 至少需要两个 `share` 贡献

```larkin
fn main() -> Void {
    let only = together {
        share 1 + 1    // E2022：together 至少需要两个 `share` 贡献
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

每个 `share` 按源码顺序贡献一个值，`together` 表达式把它们作为元组返回。零个或一个
`share` 无法组成元组；只有一个值时请直接写表达式（或使用普通块）。

### E2023 · `share` 位于 `together` 之外或被嵌套

```larkin
fn main() -> Void {
    let x = share 1    // E2023：share 位于 `together` 块之外
}
```

```larkin
fn main() -> Void {
    let (a, b) = together {
        if true {
            share 1    // E2023：不是 `together` 块的直接语句
        }
        share 2
    }
}
```

```larkin
fn main() -> Void {
    let (a, b) = together {
        share if true { 1 } else { 0 }    // 条件值写在表达式里
        share 2
    }
    println(str(a + b))
}
```

`share` 只有作为 `together` 块的直接语句时才合法。在任何 `together` 之外使用它，或在
`together` 内把它嵌套进另一个块（`if`、循环、函数体），都会被拒绝；请把条件写进被共享
的表达式内。

### E2024 · team 被用作值

```larkin
team Greeter {
    fn greet() -> Str { "hi" }
}

fn main() -> Void {
    let g = Greeter()    // E2024：`Greeter` 是 team，不能用作值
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

`team` 是静态函数命名空间，不是类型也不是值：`Team(...)`、对它赋值、把它作为参数传递或在
类型位置使用它都会报 **E2024**。team 函数没有接收者，因此使用 `self` 的 team 函数无法
调用（**E2021**）。`export team` 像导出的类或函数一样导出该命名空间。

## 5. 类型错误（E3xxx）

### E3001 · 类型不匹配

```larkin
let count: Int = "three"
```

```larkin
let count: Int = 3
```

### E3002 · 没有隐式数值转换

```larkin
let f: Float = 1
```

```larkin
let f: Float = 1 as Float
```

### E3003 · 不支持的运算符

```larkin
let n = "a" - "b"
```

```larkin
let n = 1 - 2
```

### E3004 · 条件必须是 `Bool`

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

### E3005 · 参数个数错误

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

### E3006 · 参数类型不匹配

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

### E3007 · 值不可调用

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

### E3008 · 值不能索引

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

### E3009 · 索引必须是 `Int`

```larkin
let xs = [1, 2, 3]
let first = xs["0"]
```

```larkin
let xs = [1, 2, 3]
let first = xs[0]
```

### E3010 · `if` 分支类型不匹配

```larkin
let label = if true { 1 } else { "one" }
```

```larkin
let label = if true { "one" } else { "zero" }
```

### E3011 · match 分支类型不匹配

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

### E3012 · match 未覆盖所有情况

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

### E3013 · 需要类型标注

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

### E3014 · 重新赋值类型不匹配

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

### E3015 · 返回类型不匹配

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

### E3016 · 泛型实参个数错误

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

### E3017 · `nil` 需要可选类型

```larkin
let x: Int = nil
```

```larkin
let x: Int? = nil
```

### E3018 · 解包非可选类型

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

### E3019 · 特质方法未实现

```larkin
trait Shape {
    fn area(self) -> Int
}

struct Square { side: Int }

impl Shape for Square {
    // 缺少 `area`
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

### E3020 · 特质不能用作类型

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

### E3021 · 不是结构体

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

### E3022 · 无效的类型转换

```larkin
let n = "42" as Int
```

```larkin
let n = 42
let truncated = 42.9 as Int
```

### E3023 · 空数组需要类型标注

```larkin
let items = []
```

```larkin
let items: [Int] = []
```

### E3024 · 模式类型不匹配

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

解构模式也按同样方式检查——元组模式必须与元组的元数及元素类型一致，结构体模式必须写出
主题的结构体：

```larkin
let pair: (Int, Str) = (1, "one")
let (a, b, c) = pair    // E3024：元组模式的元数不匹配
```

```larkin
let pair: (Int, Str) = (1, "one")
let (a, b) = pair
```

### E3025 · 为外部类型实现特质

```larkin
// 位于没有声明 `Int` 的模块中
impl Shape for Int {
    fn area(self) -> Int { 0 }
}
```

```larkin
// 位于声明该类型的模块中
struct Square { side: Int }

impl Shape for Square {
    fn area(self) -> Int { self.side * self.side }
}
```

### E3026 · 缺少返回值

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

### E3027 · 不支持的特性

```larkin
fn identity[T](x: T) -> T { x }
let g = identity          // 未实例化的泛型函数值
```

```larkin
fn identity[T](x: T) -> T { x }
let value = identity::<Int>(1)
```

特质约束（`[T: Show]`）与 `where` 子句已在 0.2.5-PreRelease1 实现（见 §13）；
缺少实现时改报 E3030。

### E3028 · 不支持对该类型做运行时类型判断

`Char`、`Long`、`Void`、泛型类型参数、子类别类型、函数类型与指针类型不能用 `is`/`as?`
判断：

```larkin
let value: Any = 'a'
println(str(value is Char))    // E3028：Char 没有运行时判断
```

```larkin
let value: Any = 'a'
println(str(value is Int))     // true：Char 共用整数表示
```

`as?` 的目标不能是可选类型：

```larkin
let value: Any = 1
let n = value as? Int?    // E3028：as? 不能以可选类型为目标
```

```larkin
let value: Any = 1
let n = value as? Int
```

### E3029 · 元组下标越界

```larkin
let pair: (Int, Str) = (1, "one")
println(str(pair.2))    // E3029：下标 2 超出 (Int, Str) 的范围
```

```larkin
let pair: (Int, Str) = (1, "one")
println(str(pair.0))
println(pair.1)
```

元组上的非数字字段仍然是 **E2009**；只有超出元组元数的数字字段才产生 `E3029`。

### E4001 · 可变借用与活跃借用冲突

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

### E4002 · 对已可变借用值的共享借用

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

### E4003 · 使用被借用的绑定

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

借用在其创建所在块的右花括号处结束，无需生命周期标注。

### E4004 · 借用值生命周期不足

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

### E4005 · 对不可变绑定的可变借用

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

### E4006 · 使用已移动的值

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

所有权是静态规则：`move` 不改变 VM 的值语义，但在用新的 `let` 重新绑定之前，原名不能被
读写、借用或再次移动。

## 6. 模块错误（E5xxx）

### E5001 · 找不到模块

```larkin
import util::nosuch
```

```larkin
// 需要存在 src/util/math.lk
import util::math
```

### E5002 · 导入的名字不存在

```larkin
import { helper } from util::math
```

```larkin
import { abs } from util::math
```

### E5003 · 重复导入

```larkin
import util::math
import util::math
```

```larkin
import util::math
```

### E5004 · 循环导入

```text
src/main.lk      import util::a
src/util/a.lk    import util::b
src/util/b.lk    import util::a      // 环
```

```text
src/main.lk        import util::model, util::a
src/util/model.lk  （不导入 a 或 b）
src/util/a.lk      import util::model
src/util/b.lk      import util::model
```

### E5005 · 无效的模块路径

**已保留——在 v0.1 中无法触发。** 导入路径是由标识符组成的序列，并由解析器校验，因此
`import ::util` 会被当作语法错误（**E1002**）拒绝，而不是 E5005。该错误码为未来的路径式
导入形式保留；今天书写的模块路径必须是相对标识符链 `a::b`。

```larkin
// 在 v0.1 中不是触发片段：这是语法错误（E1002）
import ::util
```

```larkin
import util::math
```

### E5006 · 导入有歧义

**已保留——在 v0.1 中无法触发。** 所有导入都带模块限定，因此两个导入不会像该错误码描述的
那样绑定同一个非限定名；本地导入名重复会报告为 **E5003**。该错误码为未来的非限定导入或类
glob 导入形式保留。

```text
// 在 v0.1 中无法触发：导入都带模块限定
// 本地名字重复会诊断为 E5003，而不是 E5006
```

```larkin
import a::value as a_value
import b::value as b_value

fn main() -> Void {
    println(str(a_value))
}
```

### E5007 · 导入私有条目

**已保留——在 v0.1 中无法触发；私有导入目前诊断为 E2013。** 导入未导出的条目当前报告为 **E2013**
（`<name>` 是私有的），`import { hidden } from util::helpers` 与
`import util::helpers::hidden` 两种写法都是如此。E5007 为未来更具体的诊断保留，v0.1
编译器不会产生该错误码。

```larkin
// 报告 E2013，而不是 E5007
import { hidden } from util::helpers
```

```larkin
// src/util/helpers.lk
export fn hidden() -> Int { 1 }
```

## 7. 配置与缓存错误（E06xx）

### E0601 · 找不到 `project.yml`

```text
$ larkin build /tmp/not-a-project
error[E0601]: `project.yml` not found at `/tmp/not-a-project`
```

```text
$ larkin build /path/to/project     # 其中包含 project.yml
```

### E0602 · 配置项类型错误

```yaml
incremental:
  enabled: "yes"      # 字符串，但需要布尔
```

```yaml
incremental:
  enabled: true
```

### E0603 · 配置项的值无效

```yaml
compiler:
  target: wasm
```

```yaml
compiler:
  target: vm
```

### E0604 · 入口文件不存在

```yaml
entry: src/app.lk     # 文件不存在
```

```yaml
entry: src/main.lk
```

### E0605 · 输出路径无效

```yaml
output: .             # 已存在的目录，不是文件路径
```

```yaml
output: build/my-app
```

### E0610 · 缓存锁超时

```text
# 另一个 larkin 进程持有 .larkin-cache/lock
$ larkin build
error[E0610]: Cache lock timeout after 5000 ms (held by PID 4242)
```

```yaml
incremental:
  lock_timeout_ms: 20000   # 慢速机器上多等一会儿
```

### E0611 · YAML 语法错误

```yaml
incremental:
	enabled: true         # 制表符缩进
```

```yaml
incremental:
  enabled: true
```

## 8. 警告（W0xxx / W06xx）

### W0001 · 未使用的变量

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

### W0002 · 未使用的导入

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

### W0003 · 不可达代码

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

### W0004 · 多余的 `mut`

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

### W0005 · 变量被遮蔽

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

### W0006 · 条目已废弃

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

### W0007 · 未使用的私有函数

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

### W0008 · 未使用的参数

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

### W0601 · project.yml 中的未知字段

```yaml
comppiler:        # 拼写错误：该字段被忽略
  optimization: 2
```

```yaml
compiler:
  optimization: 2
```

### W0602 · 未知属性

```larkin
@fastest
fn f() -> Int { 1 }
```

```larkin
@inline
fn f() -> Int { 1 }
```

### W0603 · 未知编译器指令

```larkin
#feature(experimental: true)
fn f() -> Void {}
```

```larkin
#cfg(target: "linux")
fn f() -> Void {}
```

### W0610 · 已清理过期锁

```text
.larkin-cache/lock 内容为 {"pid": 4242, ...}；进程 4242 已不存在
[larkin] removed stale cache lock left by PID 4242
```

```text
# 被遗弃/被截断的锁文件（创建时崩溃）也会在短暂宽限期后清理；
# 无需处理
```

### W0611 · 缓存条目损坏

```text
objects/<key>.json 被截断，无法解码
warning[W0611]: corrupted cache entry `.larkin-cache/objects/<key>.json`; recompiling
```

```text
# 无需处理；要完整重建可执行：
rm -rf .larkin-cache
```

### W0612 · 缓存格式不匹配

```text
manifest.json 由不同的缓存格式版本写入
warning[W0612]: cache format mismatch; rebuilding from scratch
```

```text
# 无需处理；保持编译器版本稳定即可避免该警告
```

## 9. 运行时错误（R0xxx）

运行时错误会打印诊断与调用栈，并以退出码 `1` 结束。

### R0001 · 解包 `nil`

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

### R0002 · 索引越界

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

### R0003 · 除以零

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

### R0004 · 调用栈溢出

```larkin
fn down(n: Int) -> Int {
    down(n + 1)      // 没有基准情况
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

### R0005 · 断言失败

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

### R0007 · 切片边界无效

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

### R0008 · 动态类型错误

```text
dynamic type error: expected Int, got Str
```

```text
# 清理增量缓存后重新构建；如果仍然出现，请连同打印出的调用栈上报——
# 类型检查器本应阻止这种情况
```

## 10. 第二阶段诊断（头定义、子类别、导入、惰性）

### E0201 · 没有入口函数（测试文件）

```larkin
#let ~:head_define::test = <True>

fn helper() -> Void {
}
```

```text
# 该文件是测试文件，应改用 test 子命令
./bin/larkin test path/to/file.lk
```

### E0501 · 循环导入

`main.lk` 导入 `a`，`a` 导入 `b`，`b` 又导入 `a`：

```larkin
import a
```

```larkin
# 把双方共用的声明移入第三个模块
import shared
```

### E0502 · 找不到模块

```larkin
import nope::missing
```

```larkin
# 创建路径对应的文件
import util::math
```

### E0503 · 导入项未导出

```larkin
import { helper } from util::math
```

```larkin
# 在 util/math.lk 中导出该声明
export fn helper(n: Int) -> Int { n + 1 }
```

### E0504 · 导入名冲突

```larkin
import { abs } from util::math
import { abs } from util::float
```

```larkin
import { abs } from util::math
import { abs as float_abs } from util::float
```

### E0701 · 头定义语法错误

```larkin
#let broken
```

```larkin
#let ~:head_define::test = <True>
```

### E0702 · 头定义值类型错误

```larkin
#let ~:head_define::test = <1>
```

```larkin
#let ~:head_define::test = <True>
```

### E0710 · 未声明的类型子类别

```larkin
let item: Foo::Bar = Foo { value: 1 } as Foo::Bar
```

```larkin
struct Foo { value: Int }
impl Foo::Bar { }
let item: Foo::Bar = Foo { value: 1 } as Foo::Bar
```

### E0711 · 子类别非法隐式转换

```larkin
let plain: Int = 1
let signed: Int::Signed = plain
```

```larkin
let plain: Int = 1
let signed: Int::Signed = plain as Int::Signed
```

### E0801 · 惰性初始化循环依赖

```larkin
lazy let a = b
lazy let b = a
```

```larkin
lazy let a = 1
lazy let b = a
```

### E0802 · `lazy` 修饰了不支持的目标

```larkin
lazy struct Foo { value: Int }
```

```larkin
lazy let table = compute_table()
```

### W0701 · 头定义重复

```larkin
#let ~:head_define::test = <False>
#let ~:head_define::test = <True>
```

```larkin
#let ~:head_define::test = <True>
```

### W0702 · 未识别的头定义键

```larkin
#let ~:head_define::tset = <True>
```

```larkin
#let ~:head_define::test = <True>
```

## 11. 包管理器错误（E12xx）

`E1201`–`E1206` 由 `lmm` 报告，也会在 `build`、`run`、`check`、`test`、`debug`、`lko`
与 `nestle` 之前的自动安装阶段报告。包管理器的完整说明见 [lmm.md](lmm.md)。

### E1201 · 找不到包或版本

版本要求指定的包或版本不在注册表的 `index.json` 中：

```yaml
packages:
  mathx: "9.9.9"      # 注册表只列出了 1.0.0
```

```bash
lmm info mathx        # 查看可用版本
```

```yaml
packages:
  mathx: "1.0.0"      # 固定一个存在的版本
```

标题包含包名与所请求的版本要求（`找不到包 \`mathx\`（9.9.9）`），解释文本会给出被搜索的
注册表。包名拼写错误也会产生同一个错误码；`lmm search` 会列出注册表提供的内容。

### E1202 · 无法获取包或注册表

无法获取、读取或信任注册表/归档：HTTP 或网络失败、`index.json` 无效、归档文件缺失，
或者下载的 `.lm` 与索引条目的 SHA-256 不一致：

```text
$ lmm install --registry file:///tmp/does-not-exist
error[E1202]: Cannot fetch `mathx`: cannot fetch registry index: ...
```

```bash
lmm install --registry file:///tmp/larkin-registry
```

标题包含包名与原因；解释文本会给出源注册表。本地注册表目录必须包含 `index.json` 以及
它引用的 `packages/<name>/<name>-<version>.lm` 文件。使用 GitHub 注册表时请检查 URL 与
网络连接。失败的包不会被安装。

### E1203 · 无法使用包（无效归档或发布冲突）

该包无法使用。这包括无效的归档与清单——文件损坏或不是 ZIP、清单缺失或格式错误、名称/
版本/格式非法、存在不安全条目（如 `..` 或绝对路径）、归档中有意外条目，或者依赖不是
精确版本或 `*`/`latest`（例如清单中出现 `{path: ...}` 或 `{git: ...}` 源码依赖）——无法
打包的包项目（没有 `src/*.lk`、`dependencies:` 含路径/git 条目、输出不可写），以及
**发布冲突**：该版本已存在于注册表中且不允许覆盖：

```text
$ lmm pack ../broken-package
error[E1203]: Cannot use package `../broken-package`: ... unsafe entry ...
```

```bash
lmm pack path/to/mathx -o mathx-1.0.0.lm
```

发布已存在的版本会用同一个错误码报告，原因即发布冲突：

```text
$ lmm publish path/to/mathx
error[E1203]: Cannot use package `.../mathx-1.0.0.lm`: mathx@1.0.0 is already published in this registry (use --force to overwrite)
```

请在 `project.yml` 中提升版本号后重新打包/发布，或对本地注册表用 `--force` 覆盖已有版本：

```bash
lmm publish path/to/mathx --force    # 覆盖已存在的版本（本地注册表）
```

请从干净的包源码树用 `lmm pack` 重新打包；允许的布局与清单字段见 [lmm.md](lmm.md) 第 5 节。

### E1204 · 包版本要求冲突

两个包之间，或项目与某个包之间，对同一个依赖要求了不同的版本，且没有单一版本能同时满足
双方。例如项目固定 `mathx 1.0.0`，而 `textkit 2.0.0` 声明依赖 `mathx 2.0.0`：

```yaml
packages:
  mathx: "1.0.0"
  textkit: "2.0.0"    # textkit 2.0.0 要求 mathx 2.0.0
```

```yaml
packages:
  mathx: "2.0.0"      # 同时满足两个依赖方
  textkit: "2.0.0"
```

版本要求无法合并：lmm 只解析精确版本与 `*`/`latest`，因此会报告冲突，并给出包名、版本
要求与已选版本。

### E1205 · 循环包依赖

包之间形成依赖环，因此不存在安装顺序。例如 `mathx 1.0.0` 依赖 `textkit 2.0.0`，而
`textkit 2.0.0` 又依赖 `mathx 1.0.0`：

```text
$ lmm install
error[E1205]: Circular package dependency: mathx 1.0.0 -> textkit 2.0.0 -> mathx 1.0.0
```

去掉一条依赖边，重新打包并重新发布：

```bash
lmm pack path/to/textkit -o textkit-2.0.1.lm    # 去掉它对 mathx 的依赖之后
```

链中显示闭合该环的依赖路径；在安装任何内容之前就会拒绝该环。

### E1206 · 无法更新包环境

`lmm` 无法更新 `.larkin-venv` 或其状态：环境目录或文件无法创建、写入或删除，锁文件无法
写入，下载/归档路径无法保存，或者等待环境锁超时：

```text
$ lmm install
error[E1206]: Cannot update `/path/to/project/.larkin-venv/lock`: timed out waiting for the environment lock after 20s
```

```bash
lmm install --venv /tmp/larkin-venv     # 可写的环境目录
```

标题包含路径与原因。确认该路径可写且不是只读的；若没有其他 `lmm` 进程在运行，可删除过期锁
后重试。安装失败绝不会改动项目自身的文件。

## 12. VirtualASM 库错误码（`VASM1xx` / `VASM2xx`）

VirtualASM——`vas` 扩展包与 FakeOS 演示所使用的嵌入式虚拟汇编——拥有自己的错误码：
`VASM101`–`VASM105`（汇编）与 `VASM201`–`VASM212`（运行时），消息都以 `line N: ` 开头。
它们是 VirtualASM 子系统的**库**错误码，不是编译器诊断，因此不属于上面 155 个 `E`/`W`/`R`
码的目录，也不会由解析器、检查器或字节码虚拟机抛出。在 Larkin 中它们表现为可捕获的
`CustomError(E, "VASMxxx", "line N: ...")`；在 Python 中为 `larkin.vas.VasError`。完整参考见
[vas/errors.md](vas/errors.md)。

## 13. 预发布 1 诊断（E3030–E3032）

0.2.5-PreRelease1 的语言扩展新增三个双语码，目录从 149 个增至 152 个。

### E3030 — 特质约束未满足

触发：调用泛型函数时，代入的类型实参没有实现 `[T: Show]` 或 `where` 中声明的约束。

```larkin
trait Show { fn show(self) -> Str }
fn display[T: Show](x: T) -> Str { str(x) }
fn main() -> Void { print(display(3)) }   // E3030：Int 必须实现 Show
```

修复：补上 `impl Show for Foo { ... }` 并以 `display(Foo { ... })` 调用，或去掉约束。
关联类型约束（`U::Output: Debug`）可被解析并导出到接口，但暂不检查（规范第 19.3 条）。

### E3031 — 必须是编译期常量表达式

触发：`const` 初值或默认参数值调用了函数、读取其它绑定或使用了块。仅允许字面量及对
字面量的一元运算；常量值会存入模块接口，供导入方补全省略的实参。

```larkin
const X: Int = 1 + 1                                // E3031
fn f(x: Int, y: Int = 1 + 1) -> Int { x + y }      // E3031
const MAX: Int = 1024                               // 正确
fn g(x: Int, y: Int = 10) -> Int { x + y }         // 正确
```

修复：写成字面量；需要计算的值改用 `static` 或 `let`。

### E3032 — 可变静态量需要 `&mut` 借用

触发：直接用名字给 `static mut` 绑定赋值。

```larkin
static mut COUNTER: Int = 0
fn main() -> Void { COUNTER = 5 }   // E3032
```

修复：先取独占借用，再通过指针写入：

```larkin
let p = &mut COUNTER
*p = 5
```

已有的借用冲突码 `E4001`–`E4006` 同样作用于该指针。

## 14. 预发布 2 诊断（E3033–E3034、R0018）

0.2.5-PreRelease2 的即时编程批次新增两个编译期码与一个运行时码，目录从 152 个增至 155 个。

### E3033 — 前缀 `++` / `--` 需要可赋值的目标

触发：把 `++` 或 `--` 用在不是位表达式的对象上。

```larkin
fn main() -> Void { ++1 }   // E3033
```

这两个运算符分别展开为 `i = i + 1`、`i = i - 1`，因此操作数必须是局部绑定、索引或
字段。语言有意不提供后缀 `i++`；对不可变绑定赋值报 `E2005`。

修复：声明可变绑定再使用：

```larkin
mut i = 0
++i
```

### E3034 — 契约子句内只能是条件表达式

触发：`pre { ... }` 或 `post { ... }` 中出现了声明或其它非表达式语句。

```larkin
fn f(x: Int) -> Int pre { let y = 1 } { x }   // E3034
```

修复：把计算放进函数体，子句里每行只留一个布尔条件：

```larkin
fn f(x: Int) -> Int pre { x > 0 } post { result > 0 } { x }
```

### R0018 — 契约被违反

触发：在契约强制生效时，`pre`、`post` 或 `contract_assert` 的条件求值为假。运行时
标签会指出具体子句（`contract_assert`、`pre:f` 或 `post:f`）。

```larkin
fn main() -> Void { contract_assert 1 > 2 }   // R0018
```

修复：让条件成立，或用 `--contract-level ignore|observe|enforce` 选择其它级别。
`observe` 模式只记录违规而不中断执行；`ignore` 模式不生成断言代码。该级别也参与
增量缓存键。
