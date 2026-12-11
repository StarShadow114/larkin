# 模块与导入

Larkin 程序由若干模块组成。**一个模块就是一个 `.lk` 文件**，文件路径（相对于入口文件
所在目录）定义模块路径。模块独立编译后链接在一起，它同时也是增量缓存的单位。

## 1. 模块路径

`project.yml` 指定的入口文件（`entry: src/main.lk`）位于项目的**源码根目录**。文件的
模块路径是相对于该根目录的路径，去掉 `.lk` 扩展名，并把 `/` 换成 `::`。

| 文件 | 模块路径 |
|---|---|
| `src/main.lk` | `main` |
| `src/util/math.lk` | `util::math` |
| `src/util/text/ascii.lk` | `util::text::ascii` |

入口模块*就是*根模块，没有特殊的 `crate` 或 `self` 前缀。路径片段是标识符，因此目录名
不是合法标识符时无法被引用。模块路径永远不包含 `..`，也不能逃出源码根目录——尝试这样做
会报 **E5005**。

顶层声明与顺序无关：函数可以调用同一模块中稍后声明的函数，结构体/枚举也可以引用稍后声明
的类型。

## 2. 导入形式

Larkin 有两种导入形式。

### 2.1 路径导入

```larkin
import util::math
import util::text::ascii
import util::math as m
```

`import a::b::item` 的解析顺序如下：

1. 如果相对源码根目录存在 `a/b/item.lk`，则导入该**模块**，并以最后一段（`item`）绑定。
   使用时需要限定：`item::function()`。
2. 否则把 `item` 当作模块 `a::b` 的**导出条目**直接导入。

别名形式 `import path as name` 总是把结果绑定为 `name`。

```larkin
import util::math
import util::text::ascii as ascii

fn main() -> Void {
    println(str(math::abs(-3)))
    println(ascii::upper("hi"))
}
```

### 2.2 具名导入

```larkin
import { abs, sign as sign_of } from util::math
```

列出的每个名字都必须由目标模块**导出**。`x as y` 在本地重命名。具名导入之后可以直接使用
非限定名：

```larkin
import { abs } from util::math

fn main() -> Void {
    println(str(abs(-3)))
}
```

### 2.3 导出

只有标记为 `export` 的声明对其他模块可见：

```larkin
export fn abs(n: Int) -> Int {
    if n < 0 { -n } else { n }
}

fn private_helper() -> Int { 0 }   // 在本文件之外不可见
```

`export` 适用于函数、结构体、枚举与特质。未导出的条目对其模块私有：从其他模块导入或引用
它们是 **E5007**（私有导入）或 **E2013**（私有条目）。

## 3. 解析与诊断

| 情况 | 错误码 |
|---|---|
| 模块文件不存在 | **E0502** 找不到模块 |
| 导入的名字未被模块导出 | **E0503** 导入的名字不存在 |
| 两个导入绑定同名 | **E0504** 重复导入 |
| 导入图存在环 | **E0501** 循环导入 |
| 路径格式错误（`::a`、`a::`、`a..b`、越出根目录） | **E5005** 无效的模块路径 |
| 两个导入绑定同一个非限定名 | **E5006** 导入有歧义 |
| 导入未导出的条目 | **E5007** 导入私有条目 |

`E0501` 会打印完整的导入链，例如 `main -> util::a -> util::b -> util::a`，并在闭合
环的导入处给出标注。

## 4. 名字解析

每个模块按以下顺序解析：

1. 收集自身顶层声明（两遍，因此顺序无关）；
2. 绑定导入；
3. 在函数体内解析局部变量与参数（最内层作用域优先）。

由此得出：

* 局部绑定会遮蔽同名的模块级函数；这通常是错误，会产生警告 **W0005**。
* 两个模块可以声明同名条目；只有被*导入*的名字才会冲突，这正是 `E0504`/`E5006`
  报告的情况。
* 当前模块的私有条目在模块内部与导出条目同样可见。

## 5. 环

模块必须构成有向无环图。循环导入会被拒绝：

```text
src/main.lk          import util::a
src/util/a.lk        import util::b
src/util/b.lk        import util::a      // 此处 E0501
```

修复环的方法是把共享声明移到第三个模块，让双方都导入它：

```text
src/main.lk          import util::model, util::a
src/util/model.lk    （不导入 a 或 b）
src/util/a.lk        import util::model
src/util/b.lk        import util::model
```

接口让这一切代价很低：模块的导出签名在其函数体检查之前收集，但环仍然不是合法的编译顺序，
因此会被直接拒绝，而不是变成部分构建。

## 6. 入口模块规则

`entry` 指定的模块是导入图的根，它必须定义：

```larkin
fn main() -> Void {
    // 程序入口
}
```

缺少 `main` 是 **E2016**。`main` 没有参数，返回 `Void`。所有模块的顶层声明注册完成后，
虚拟机会调用它一次。

## 7. 完整示例

```text
hello/
  project.yml
  src/main.lk
  src/util/math.lk
  src/util/text.lk
```

`src/util/math.lk`：

```larkin
export fn abs(n: Int) -> Int {
    if n < 0 { -n } else { n }
}

export fn max(a: Int, b: Int) -> Int {
    if a > b { a } else { b }
}
```

`src/util/text.lk`：

```larkin
import util::math

export fn distance_label(a: Int, b: Int) -> Str {
    let d = math::abs(a - b)
    if d == 0 { "same" } else { "different" }
}
```

`src/main.lk`：

```larkin
import util::text
import { max } from util::math

fn main() -> Void {
    println(text::distance_label(3, 3))
    println(str(max(2, 7)))
}
```

```text
same
7
```

## 8. 模块路径与缓存

每个模块都是独立的增量单元。模块的缓存键取决于自身源码哈希以及所有传递依赖的**接口
哈希**，因此在 `util::math` 中修改私有辅助函数会重新编译 `util::math`，但 `util::text`
与 `main` 仍可命中缓存，因为它们看到的 `util::math` 接口没有变化。修改 `export fn` 的
签名会改变接口哈希，并使所有传递依赖失效。详见
[incremental-build.md](incremental-build.md)。


## 9. 导入形式、目录模块与头定义

Larkin 支持五种导入写法。模块路径中 `::` 与 `.` 等价；目录模块是该目录下的
`mod.lk` 文件：

```larkin
import util::math                    // 绑定 `math`
import util::geo as g                // 绑定 `g`
import { abs, sign } from util::math // 绑定 `abs` 与 `sign`
import * from lib::strings           // 绑定所有导出名
from util::math import abs as abs2   // 绑定 `abs2`
```

导入先相对于导入文件所在目录解析，再查找项目根目录（含 `project.yml` 的目录），最后
是声明依赖的根目录。`path::to::module` 对应 `path/to/module.lk`；若该文件不存在，
则对应 `path/to/module/mod.lk`。

导入错误包括：**E0501**（循环导入，打印完整链）、**E0502**（找不到模块）、
**E0503**（名字不存在或未导出）、**E0504**（两个导入绑定同一本地名，用 `as`
重命名）。

### 头定义与 `.lki` 文件

模块可以带一个同名的 `.lki`（Larkin Include）文件；任意 `.lk` 文件也可以在开头写
`#let` 头定义。两者都在词法分析之前收集，详见
[project-config.md](project-config.md#11-header-definitions-let)。
