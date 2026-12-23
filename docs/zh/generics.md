# 泛型与单态化

泛型声明让一份定义服务多种具体类型。Larkin 通过**单态化**实现泛型：每个具体实例都被
编译成自己的函数（或自己的具名类型），而不是在运行时被擦除或装箱。

## 1. 语法

类型参数写在名字后面的方括号中：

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

调用与字面量可以显式提供具体类型实参，也可以让它们被推断：

```larkin
fn main() -> Void {
    let n = identity[Int](41)
    let s = identity("inferred")        // T 推断为 Str
    let p = Pair[Int, Str] { first: 1, second: "one" }
    println(str(n) + " " + s)
}
```

如果类型参数无法推断，绑定处需要标注（**E3013**）。类型实参个数错误是 **E3016**。

## 2. 单态化细节

泛型函数**在每个定义模块中编译一次**作为模板。当某个编译单元以具体类型实参调用泛型
函数时，类型检查器会记录：

* `mono_args` —— 按声明顺序排列的具体类型；
* `mono_key` —— 特化后的函数名，例如 `util::identity$Int` 或
  `main::Pair$Int$Str`。

随后链接器会为所有单元中出现的每个 `mono_key` 克隆模板函数体。结果每个实例都是一个真实
的字节码函数。由于运行时值带有动态标签，特化后的函数体在结构上完全相同，但它们确实作
为不同函数存在——这是单态化，不是类型擦除。

示例：

```larkin
// src/util.lk
export fn identity[T](value: T) -> T { value }

// src/main.lk
fn main() -> Void {
    let a = identity[Int](1)
    let b = identity[Str]("one")
}
```

链接之后存在两个字节码函数：

```text
util::identity$Int
util::identity$Str
```

命名规则是：

```text
<定义模块>::<泛型名>$<实参1>$<实参2>…
```

类型实参使用标准类型拼写：`Int`、`Str`、`[Int]`、`Int?`、`Pair[Int, Str]`。嵌套的泛型
实例会平铺进名字中，因此 `identity[[Int]]` 变成 `util::identity$[Int]`，
`identity[Pair[Int, Str]]` 变成 `util::identity$Pair[Int, Str]`。

泛型**结构体与枚举**是具名的：`Pair[Int, Str]` 与 `Pair[Str, Int]` 是不同类型，
也都不同于 `Pair[Int, Int]`。泛型结构体的字段按实例布局；泛型枚举的变体携带实例化类型
的负载。

## 3. 泛型方法与 impl 块

`impl` 块可以打开类型自身的参数（`impl Box[T]`），这样同一个块就能服务所有实例：

```larkin
struct Box[T] {
    value: T,
}

impl Box[T] {
    fn get(self) -> T { self.value }

    fn replace(self, value: T) -> Box[T] {
        Box[T] { value: value }
    }

    // 方法可以在 impl 参数之上再声明自己的参数
    fn map[U](self, f: fn(T) -> U) -> Box[U] {
        Box[U] { value: f(self.value) }
    }
}
```

impl 的参数在每个调用点由接收者的类型实参绑定：`Box[Int].get` 返回 `Int`，
`Box[Str].get` 返回 `Str`。泛型方法既可以按推断调用（`b.map(double)`），也可以显式给出
类型实参（`b.map[Str](str)`）；显式方法类型实参与泛型调用遵循同一套方括号规则
（见 [brackets.md](brackets.md)）。

具体类型的 impl（`impl Box[Int]`）依然有效；同一个泛型 impl 不得为同一具体类型重复定义
同名方法。特质实现遵循同样的规则，包括泛型特质与泛型 impl 头部：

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

`impl` 块必须位于声明该类型的模块中，否则是 **E3025**。类型参数上的特质约束仍然不受
支持（第 4 节）。

## 4. 特质约束（0.2.5-PreRelease1）

函数的类型参数表可以声明约束：

```larkin
fn print_all[T: Show](items: [T]) -> Void {
    for i in 0..len(items) { println(items[i].show()) }
}
```

也可在函数体前用 `where` 子句追加约束，并用 `+` 组合：

```larkin
fn format[T](x: T) -> Str where T: Show + Eq { str(x) }
```

函数实例化（含 `::<...>` 显式实例化）时，检查器代入实际类型实参，逐条确认存在
`impl Trait for Type` 块。缺少实现报 **E3030**；单态化与 `FnSig` 接口不变。
关联类型约束（`U::Output: Debug`）可解析并导出到接口，但暂不检查（规范第 19.3 条）。

约束仅限函数：`struct S[T: Foo]` 报 **E1012**。泛型函数体仍按字面检查，因此约束
不会让特质方法能在无约束的值上调用——它是调用点的要求，不是新的派发机制。
仍刻意不提供的：

* 参数/返回位置的 `impl Trait` —— **E3027**；
* 动态特质对象（`dyn Trait`）——把特质当类型用报 **E3020**；
* 泛型类与按类型重载方法 —— **E3027**。

特质始终是静态派发：方法调用在编译期根据接收者的具体类型解析。见
[language-reference.md](language-reference.md) §27.1 与规范第 11、19.3 条。

## 5. 泛型元数与推断

元数由声明固定。`Pair` 恰好接受两个类型实参；`identity` 恰好接受一个。

```larkin
let bad1: Pair[Int] = ...           // E3016
let bad2 = identity[Int, Str](1)    // E3016
```

推断使用调用处的实参类型：

```larkin
let x = identity(42)        // T = Int
let y = identity("text")    // T = Str
let z = identity([1, 2])    // T = [Int]
```

即使推断可以工作，也可以显式提供类型实参；显式列表总是优先，并与声明核对。

## 6. 运行时表示

由于虚拟机为每个值打动态标签：

* `Int` 与 `Pair[Int, Str]` 内部的 `Int` 表示相同；
* 特化函数不会改变指令序列——每个 `mono_key` 生成相同的字节码；
* 数组、元组与结构体统一存储元素值；
* 枚举负载按变体存储，并按变体的负载下标读取。

因此单态化关乎的是**类型身份与名字解析**，而不是不同的机器表示。`$` 编码的名字是稳定且
可观察的结果：诊断、`dump-ast` 与调用栈都会显示它们，缓存也为每个实例保存一份编译结果。

## 7. 缓存内容

存在哪些实例由整个程序的调用点决定，因此链接发生在所有单元检查完成之后。单元对象保存
该单元的泛型**模板**以及它自身代码引用的 `mono_key`。当另一个单元开始使用新实例时，
链接器从定义单元的模板克隆它。这样增量缓存是诚实的：修改 `identity` 的私有函数体会重新
编译 `util`，而现有特化会在链接时从新模板重建。

## 8. 小结

| 特性 | 是否支持 |
|---|---|
| 泛型函数 `fn f[T](x: T) -> T` | 支持 |
| 泛型结构体与枚举 | 支持 |
| 泛型特质 | 支持 |
| 显式类型实参 `f[Int](x)` | 支持 |
| 从实参推断 | 支持 |
| 每个实例单态化为独立字节码 | 支持（`.mono_key`） |
| 在 `impl` 块上声明类型参数（`impl Box[T]`） | 支持 |
| 泛型方法（`fn map[U](...)`） | 支持 |
| 方法类型实参（`value.map[Str](...)`） | 支持 |
| 特质约束 / `where` | 支持 —— 缺少实现报 **E3030** |
| `impl Trait`、`dyn Trait` | 不支持 —— **E3027** / **E3020** |
| 泛型函数值 `f::<Int>`（turbofish） | 支持 |
| 未实例化的泛型函数值（`let g = f`） | 不支持 —— **E3027** |
