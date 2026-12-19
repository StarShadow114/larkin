# Larkin 模块管理器（`lmm`）

`lmm` 是 Larkin 的包管理器。它把第三方 Larkin 包安装到项目本地的环境
（`.larkin-venv`）中，校验并解包 `.lm` 包归档，并把包发布到注册表。它随编译器一起
分发，只使用 Python 标准库，因此不需要额外安装任何东西。

默认注册表是 GitHub 仓库
[`StarShadow114/larkin-packages`](https://github.com/StarShadow114/larkin-packages)
（分支 `main`），任何人都可以通过 pull request 贡献；本地目录或 `file://` 注册表可以
离线使用，也用于测试。

## 1. 概述

Larkin **包**是扩展名为 `.lm` 的 ZIP 归档，理念上类似 Python 的 wheel：

* 包内含 `larkin-package.json` 清单，以及 `src/` 下的 `.lk`/`.lki` 源码；
* 使用方项目在 `project.yml` 的 `packages:` 下声明它；
* 它被安装到项目的 `.larkin-venv/` 目录，并以包名作为命名空间导入（`import mathx`、
  `import mathx::shapes`……）。

包管理器有两个等价的入口：

```bash
lmm install                     # PATH 上的独立命令（bin/lmm）
larkin lmm install              # larkin 启动器的子命令
python3 -m larkin.lmm install   # 直接运行模块
```

`larkin lmm ...` 会把参数原样转交给同一个 `lmm` 命令行解析器，因此本页的每条命令和每个
选项在两种写法下都可用。

自动安装把包管理器接入常规工具链：`larkin build`、`run`、`check`、`test`、`debug`、
`lko` 与 `nestle` 都会解析声明的包导入，语言服务器的项目索引也会解析它们。缺失（或版本
不符）的已声明包会自动触发 `lmm` 下载/安装；已按所需版本与校验和安装好的包不需要网络。

`lmm` 不是系统包管理器，不会在项目之外安装任何东西；它的版本要求语言也刻意保持很小
（只支持精确版本与 `*`/`latest`，见第 13 节）。

## 2. 快速开始

下面的走查使用一个名为 `mathx` 的包（源码见第 6 节）：根模块 `mathx` 导出 `abs` 与
`twice`，`mathx::shapes` 模块导出 `Shape` 与 `Circle` 类。使用本地目录注册表可以让示例
完全离线；把 `lmm.registry` 换掉即可改用默认的 GitHub 注册表。

**第 1 步——打包**（源码树见第 6 节）：

```bash
lmm pack path/to/mathx -o mathx-1.0.0.lm
```

**第 2 步——发布到本地注册表**（即包含 `index.json` 与
`packages/<name>/<name>-<version>.lm` 的目录；`lmm publish` 会就地更新本地注册表）：

```bash
lmm publish path/to/mathx --file mathx-1.0.0.lm \
    --registry file:///tmp/larkin-registry
```

**第 3 步——声明并使用这个包**（`project.yml`）：

```yaml
name: demo
entry: src/main.lk
packages:
  mathx: "1.0.0"
lmm:
  registry: file:///tmp/larkin-registry
```

```larkin
// src/main.lk
import mathx
import mathx::shapes

fn main() -> Void {
    println(str(mathx::abs(-3)))       // 3
    println(str(mathx::twice(21)))     // 42
    let c = shapes::Circle(2)
    println(str(c.area()))             // 12
}
```

**第 4 步——安装并运行**：

```bash
lmm install          # 把 mathx 下载安装到 .larkin-venv
lmm list             # mathx 1.0.0
larkin run           # 打印 3、42 和 12
```

这里的 `lmm install` 可以省略：`larkin run` 第一次会自动下载并安装 `mathx`。如果项目使用
默认注册表，删掉 `lmm:` 段并声明 `packages: { mathx: "1.0.0" }`（或使用
`lmm add mathx@1.0.0`）。

如果 `lmm` 不在 `PATH` 上，可以使用 `./bin/lmm`、`larkin lmm ...` 或
`python3 -m larkin.lmm ...`。

注册表中发布的一个真实官方扩展包是 **`vas`**（显示名 **VirtualASM**）1.0.0——Larkin 的
嵌入式虚拟汇编（汇编器、虚拟机、中断、FakeOS 引导演示）。用
`larkin lmm add vas@1.0.0`（或 `packages: vas: "1.0.0"`）添加它，然后 `import vas` 并使用
`vas::assemble`、`vas::run`、`vas::exec`、`vas::runvasfile` 及其他 `vas::` 原语。该包在
[vas/index.md](vas/index.md) 与 [version/v0.2.4.md](version/v0.2.4.md) 第 7.4 节中说明。
它的 `.lm` 归档打包了 `README.md` 与位于 `docs/ASM-PRIMER.md` 的汇编速成手册（包可以包含
`docs/*.md`；见第 5.1 节）。

## 3. `project.yml` 中的包配置

两个配置段都位于项目 `project.yml` 的顶层：

```yaml
packages:
  mathx: "1.0.0"
  textkit: {version: "2.0.0", registry: "file:///path/to/registry"}
lmm:
  registry: https://raw.githubusercontent.com/StarShadow114/larkin-packages/main
  venv: .larkin-venv
  timeout: 20
```

### 3.1 `packages`

`packages` 是从包名到版本要求字符串或映射（含 `version` 与可选 `registry`）的映射：

| 写法 | 含义 |
|---|---|
| `mathx: "1.0.0"` | 要求精确版本 `1.0.0`。 |
| `mathx: "*"` 或 `mathx: latest` | 要求注册表中最新的版本。 |
| `textkit: {version: "2.0.0", registry: "file:///path/to/registry"}` | 要求 `2.0.0`，并使用该包专属的注册表，覆盖项目级注册表。 |
| `textkit: {registry: "..."}` | 省略 `version`，版本要求默认为 `*`。 |

规则：

* 包名必须匹配 `[a-z][a-z0-9_]*`（同时也是合法的模块路径段）。非法包名是 **E0603**。
* 版本要求是精确版本（例如 `1.0.0`）或 `*`/`latest`；其他形式是 **E0603**，非字符串的
  要求是 **E0602**。
* 包名不能同时出现在 `dependencies` 中；两处都声明是 **E0603**。
* 包级映射只接受 `version` 与 `registry`；未知键是 **W0601** 警告。
* `registry` 为空字符串或非字符串分别是 **E0603** / **E0602**。
* 条目的顺序无关紧要。包自身声明的依赖会被传递解析（第 8.3 节）。

### 3.2 `lmm`

| 字段 | 类型 | 默认值 | 含义 |
|---|---|---|---|
| `registry` | 字符串（URL 或目录） | `https://raw.githubusercontent.com/StarShadow114/larkin-packages/main` | 用于查找和下载包的注册表。 |
| `venv` | 路径（字符串） | `.larkin-venv` | 环境目录；相对项目根，也可为绝对路径。 |
| `timeout` | 数值（秒） | `20` | 网络与等待锁的超时；必须为正数。 |

`registry`/`venv` 不是字符串是 **E0602**；空值或非正数的 `timeout` 是 **E0603**。`lmm`
下的未知键是 **W0601** 警告。

### 3.3 注册表与环境设置的优先级

* **注册表**：`packages` 中某个包的 `registry` 只作用于该包；否则依次取命令行
  `--registry`、环境变量 `LMM_REGISTRY`、`project.yml` 中的 `lmm.registry`，最后是内置
  默认值（raw GitHub）。
* **环境目录**：依次取 `--venv`、`LMM_VENV`、`lmm.venv`，最后是项目根下的
  `.larkin-venv`。
* **超时**：依次取 `LMM_TIMEOUT`、`lmm.timeout`，最后是 `20` 秒。

`--project` / `-C` 指定项目根；不指定时使用当前目录（或最近的包含 `project.yml` 的
目录，与其他 `larkin` 命令一致）。命令行选项只影响本次调用，绝不修改 `project.yml`；
只有 `lmm add` 与 `lmm remove` 会修改它。

## 4. 在代码中使用包

### 4.1 导入形式

包以包名作为模块路径的第一段导入。五种导入形式都适用于包：

```larkin
import mathx                           // 绑定 `mathx`（包根模块）
import mathx as m                      // 把整个包根绑定为 `m`
import mathx::text                     // 绑定模块 `text`
import { Shape } from mathx::shapes    // 绑定导出的名字
import * from mathx::shapes            // 绑定全部导出名字
from mathx::shapes import Circle       // `from ... import` 形式
```

```larkin
import mathx
import mathx::text
import { Circle, Shape } from mathx::shapes

fn main() -> Void {
    println(str(mathx::abs(-3)))        // 3
    println(text::shout("hi"))          // hi!
    let s: Shape = Circle(2)
    println(str(s.area()))              // 12
}
```

包内部的模块必须用**完整包路径**导入兄弟模块：

```larkin
// mathx/src/text.lk
import mathx                            // 包根模块 `mathx`

export fn shout(s: Str) -> Str { s + "!" }
```

### 4.2 模块名、导入解析与扫描

在包归档中，`src/mod.lk` 是包根模块（以 `<pkg>` 导入），`src/foo.lk` 是 `<pkg>::foo`，
`src/foo/bar.lk` 是 `<pkg>::foo::bar`，`src/foo/mod.lk` 是 `<pkg>::foo`。

编译器中的导入解析：

* 如果路径第一段是已安装包或已声明 `dependencies` 条目的名字，则剩余路径在该根内查找
  （`mathx::shapes` → `.larkin-venv/packages/mathx/src/shapes.lk`）。
* 否则依次在导入文件所在目录、项目源根、项目根，以及额外根（测试目录与内置 `stdlib/`）
  中查找。

已声明的包会在模块发现**之前**安装，因此缺失的包会报 **E12xx** 诊断，而不会级联出一堆
`E0502` 导入错误。

`.larkin-venv/` 不属于项目源码树：LSP 的目录扫描会跳过它，`larkin fmt` 会跳过它，包也
不会被当作项目模块参与整项目扫描。`larkin new` 创建的项目中，`.gitignore` 已包含
`.larkin-venv/`；已有项目请自行加上这一行。

## 5. `.lm` 包格式

### 5.1 归档布局

`.lm` 文件是布局固定且最小的 ZIP 归档：

```text
mathx-1.0.0.lm
├── larkin-package.json     # 清单（必需）
├── README.md               # 可选
├── LICENSE                 # 可选
├── docs/                   # 可选文档
│   └── ASM-PRIMER.md
└── src/
    ├── mod.lk              # 包根模块 `mathx`
    ├── text.lk             # `mathx::text`
    └── shapes.lk           # `mathx::shapes`
```

* `src/**/*.lk` 与 `src/**/*.lki` 是包的源码；`.lki` 伴随头与普通项目一样生效。
* 归档根允许可选的 `README.md` 与 `LICENSE` 文件作为元数据，并允许 `docs/*.md` 下的可选
  Markdown 文档（例如 `vas` 包中的 `docs/ASM-PRIMER.md`）。这些文件会随包解压，但不是可导入
  的模块。
* **不允许其他条目。** 含意外顶层文件、`src/` 或 `docs/` 之外的路径、绝对路径、包含 `..`
  的条目、反斜杠、重复条目、符号链接或任何其他非普通文件的归档会以 **E1203** 拒绝。

### 5.2 清单（`larkin-package.json`）

清单是位于归档根的一个 JSON 对象：

```json
{
  "format": "larkin-lm",
  "format_version": 1,
  "name": "mathx",
  "version": "1.0.0",
  "description": "Small math helpers",
  "authors": ["Larkin Demo"],
  "larkin": "0.2.4",
  "dependencies": {},
  "files": [
    "README.md",
    "src/mod.lk",
    "src/shapes.lk",
    "src/text.lk"
  ]
}
```

| 字段 | 类型 | 必需 | 含义 |
|---|---|---|---|
| `format` | 字符串 | 是 | 必须为 `"larkin-lm"`。 |
| `format_version` | 整数 | 是 | 本版本中必须为 `1`。 |
| `name` | 字符串 | 是 | 包名，`[a-z][a-z0-9_]*`。 |
| `version` | 字符串 | 是 | 包版本（第 5.3 节）。 |
| `description` | 字符串 | 否 | 自由格式的简介（默认 `""`）。 |
| `authors` | 字符串数组 | 否 | 自由格式的作者元数据（默认 `[]`）。 |
| `larkin` | 字符串 | 否 | 打包该归档的工具链的数字版 Larkin 版本（例如 `"0.2.4"`；默认 `""`）。 |
| `dependencies` | 映射 | 否 | `名字 → 版本要求`；要求为精确版本或 `*`/`latest`，默认 `{}`。 |
| `files` | 字符串数组 | 是 | 除 `larkin-package.json` 外的全部归档条目，已排序；必须与归档内容完全一致。 |

清单缺失或格式错误、`format` 或 `format_version` 未知、包名/版本非法、依赖不是精确版本或
`*`/`latest`（包括 `{path: ...}`、`{git: ...}` 这样的源码依赖）、`files` 列表与归档不一致，
或者归档中出现意外条目，都会报 **E1203**。

### 5.3 名称、版本与版本要求

* **包名**匹配 `[a-z][a-z0-9_]*`；全小写，首字母之后可以包含数字与下划线。
* **版本**的形式为 `MAJOR[.MINOR[.PATCH]][-suffix][+build]`，例如 `1`、`1.2`、`1.2.3`、
  `2.0.0-rc.1` 或 `1.0.0+build.5`。
* **版本要求**要么是精确版本字符串，要么是 `*`/`latest`。`*`/`latest` 在安装时选择注册表
  中列出的最高版本，按其 `MAJOR.MINOR.PATCH` 核心数字排序（预发布版排在对应正式版之前）；
  它不是范围。省略版本要求（`{}` 或 `{version: ""}`）等价于 `*`。
* 包清单中记录的传递依赖遵循同样的规则：精确版本或 `*`/`latest`。彼此冲突的要求报
  **E1204**；包之间的依赖环报 **E1205**。
* 为了让构建可复现，请在 `project.yml` 中固定精确版本；使用 `*` 时最新版本可能随安装
  时刻变化。

### 5.4 校验、校验和与确定性

打包、发布或安装归档时，`lmm` 会检查：

1. 文件是可读的 ZIP 归档，未压缩总大小不超过 64 MiB、条目不超过 4096 个，且只包含普通
   文件与目录；
2. 存在 `larkin-package.json` 并通过上述清单规则，且其 `files` 列表与其他归档条目完全
   一致；
3. 每个归档条目都安全且被允许（无绝对路径、无 `..`、无反斜杠、无重复条目、无符号链接、
   无意外条目）；
4. 名称与版本合法，且每个依赖要求都是精确版本或 `*`/`latest`；
5. 对于从注册表下载的归档，其 SHA-256 与 `index.json` 中记录的 `sha256` 一致（不一致
   报 **E1202**），且清单中的名称/版本与索引条目一致。

打包是**确定性的**：条目按固定顺序写入并使用固定时间戳，因此同样的源码打包两次会得到
逐字节相同的 `.lm` 文件，从而得到相同的 SHA-256。校验和标识归档内容，但不是签名，也不
证明发布者身份。

## 6. 编写与打包

### 6.1 包源码布局

包就是一个普通的 Larkin 项目。它的 `project.yml` 携带包元数据（`name`、`version`、
`description`、`authors`），并在 `packages:` 下列出自己的依赖；入口文件是 `src/mod.lk`。

```text
mathx/
├── project.yml
└── src/
    ├── mod.lk          # 包根模块：mathx
    ├── text.lk         # mathx::text
    └── shapes.lk       # mathx::shapes
```

`mathx/project.yml`：

```yaml
name: mathx
version: 1.0.0
description: Small math helpers
authors: ["Larkin Demo"]
entry: src/mod.lk
packages: {}            # 本包的依赖（如有）
```

```larkin
// mathx/src/mod.lk
export fn abs(n: Int) -> Int {
    if n < 0 { -n } else { n }
}

export fn twice(n: Int) -> Int { n * 2 }
```

```larkin
// mathx/src/text.lk
import mathx

export fn shout(s: Str) -> Str { s + "!" }
```

```larkin
// mathx/src/shapes.lk
export class Shape {
    let name: Str

    fn init(name: Str) -> Void {
        self.name = name
    }

    fn area(self) -> Int { 0 }
}

export class Circle(Shape) {
    let radius: Int

    fn init(radius: Int) -> Void {
        super.init("circle")
        self.radius = radius
    }

    fn area(self) -> Int { 3 * self.radius * self.radius }
}
```

编写时需要注意：

* 使用者应该看到的一切都要标 `export`。包内部导入使用完整包路径（`import mathx`、
  `import mathx::text`），绝不使用相对路径或项目本地路径。
* 包必须有 `src/mod.lk`：它就是 `import <pkg>` 背后的模块。
* 打包时，包自身的 `packages:` 段会被复制到清单的 `dependencies`。那里只应声明精确版本
  或 `*`。
* 包就是一个普通项目：`larkin check`、`larkin run`、`larkin test` 可以直接作用于它，
  开发期间它自己声明的包也会自动安装。

### 6.2 `lmm pack` 步骤

```bash
lmm pack mathx                      # 写出 mathx/dist/mathx-1.0.0.lm
lmm pack mathx -o dist/mathx.lm     # 显式指定输出路径
lmm pack                            # 打包当前目录中的项目
```

`lmm pack [path] [-o OUT]` 读取 `path`（默认 `.`），按第 5 节校验元数据与源码，并写出
确定性的 `.lm` 归档。不带 `-o` 时写到 `<project>/dist/<name>-<version>.lm`；若 `-o` 指向
目录（或以 `/` 结尾），同名文件会放在该目录中。元数据错误、不安全文件、缺少 `src/*.lk`、
不支持的 `dependencies:`（请改用 `packages:`）、无效的版本要求或无法写入的输出路径报
**E1203**。打包不会访问注册表；成功时打印 `packed <path>`。

## 7. 注册表

### 7.1 仓库布局

默认注册表是 GitHub 仓库 `StarShadow114/larkin-packages` 的 `main` 分支。它的 raw 基础
URL——即默认的 `lmm.registry`——是：

```text
https://raw.githubusercontent.com/StarShadow114/larkin-packages/main
```

仓库布局如下：

```text
larkin-packages/
├── index.json
└── packages/
    ├── mathx/
    │   └── mathx-1.0.0.lm
    └── textkit/
        └── textkit-2.0.0.lm
```

每个 `.lm` 位于 `packages/<name>/<name>-<version>.lm`，每个版本都在 `index.json` 中列出。
注册表就是这些文件：任何静态 HTTP 服务器、GitHub raw URL、本地目录或 `file://` URL，
只要具备这个布局就能工作。当注册表是 GitHub raw 基础地址时，lmm 对 `index.json` 与 `.lm`
文件都会优先尝试 GitHub Contents API：它直接返回仓库当前内容（因此刚合并的包立刻可被发现，
在 raw 主机不可靠的网络中也能使用默认注册表），若 API 被限流或不可达，再依次回退到 raw
CDN、等价的 `https://github.com/<owner>/<repo>/raw/<branch>/…` URL 以及 jsDelivr CDN URL。

### 7.2 `index.json`

```json
{
  "format": "larkin-index",
  "format_version": 1,
  "packages": {
    "mathx": {
      "description": "Small math helpers",
      "versions": {
        "1.0.0": {
          "file": "packages/mathx/mathx-1.0.0.lm",
          "sha256": "9f2c…e41a",
          "dependencies": {},
          "authors": ["Larkin Demo"],
          "larkin": "0.2.4"
        }
      }
    }
  }
}
```

* `format` 必须为 `"larkin-index"`，`format_version` 必须为 `1`。
* `packages.<name>.versions.<version>` 包含：
  * `file` —— 归档的安全相对路径（约定为 `packages/<name>/<name>-<version>.lm`）；
  * `sha256` —— **必需**：`.lm` 文件的完整 64 位十六进制 SHA-256（上例中省略了中间
    部分）。获取包时摘要缺失或格式错误报 **E1202**；
  * `dependencies` —— 来自包清单的依赖映射（默认 `{}`）；
  * 可选的 `description`、`authors` 与 `larkin` 元数据，`lmm publish` 会从清单写入。
* `packages.<name>.description` 是可选包简介，供 `lmm search` 与 `lmm info` 显示。
* `index.json` 缺失、不可读、格式错误或 `format` 不对，报 **E1202**。索引中列出的版本若
  对应 `.lm` 文件缺失，同样报 **E1202**。

### 7.3 用 `lmm publish` 发布

```bash
lmm publish mathx --dry-run
lmm publish mathx -m "add mathx 1.0.0" --token "$GITHUB_TOKEN"
lmm publish mathx --file dist/mathx-1.0.0.lm
lmm publish mathx --registry https://raw.githubusercontent.com/StarShadow114/larkin-packages/main
```

`lmm publish [path]` 把 `path` 处的包——项目目录，或直接给出的 `.lm` 文件——发布到注册表。
它会打包项目（或使用 `--file pkg.lm` 指定的预构建归档），校验它，计算 SHA-256，并把该
版本加入注册表索引（`dependencies` 来自清单）。若该版本已存在且未给 `--force`，发布会
被拒绝。带 `--dry-run` 时只做校验并报告将要发布的内容，不上传任何东西。

对于 GitHub 注册表，`lmm publish` 使用 GitHub API 和 `--token TOKEN`（或 `GITHUB_TOKEN` /
`GH_TOKEN` 环境变量）提供的令牌：必要时 fork 注册表仓库，把 fork 的基础分支快进到上游，
创建唯一分支，提交 `.lm` 文件与基于当前上游索引生成的 `index.json`，并以 `-m` 给出的消息
打开 pull request。唯一分支名让重试发布不会复用过期分支，读取最新索引则避免一次发布把另一个
包从索引中删掉。在维护者审查并合并该 PR 之前，其他用户看不到这个包。`--registry URL` 可以
选择其他注册表；本地目录或 `file://` 注册表会被就地更新（不需要令牌或网络）。

### 7.4 手动 PR 流程

`lmm publish` 只是便利工具；注册表就是普通文件，任何人也可以用普通 pull request 贡献：

1. Fork `StarShadow114/larkin-packages` 并创建分支。
2. 用 `lmm pack` 打包，并把归档复制到 `packages/<name>/<name>-<version>.lm`。
3. 在 `index.json` 的 `packages.<name>.versions.<version>` 下添加或更新条目：`file`、
   `sha256` 与 `dependencies`；可在包级可选地添加 `description`、`authors` 与 `larkin`。
   可用任意 SHA-256 工具计算摘要，例如：

   ```bash
   sha256sum packages/mathx/mathx-1.0.0.lm
   ```

4. 在同一个 pull request 中提交 `.lm` 与 `index.json` 的改动。如果归档中包含包的 README、
   LICENSE 或 `docs/*.md` 文档，它们会随包解压，并作为归档元数据对 `lmm` 用户可见（例如
   `vas` 的 `docs/ASM-PRIMER.md`）。

维护者审查并合并 PR 后，raw URL
`https://raw.githubusercontent.com/StarShadow114/larkin-packages/main/…` 就会提供新文件，
`lmm install` / `lmm add` 也能看到新版本。已发布的版本必须保持同一归档：替换已发布的
`<name>-<version>.lm` 会改变它的 SHA-256，并破坏固定该版本的项目。

### 7.5 本地注册表

本地注册表就是按第 7.1 节布局的目录。用普通路径或 `file://` URL 指向它
（`project.yml`）：

```yaml
packages:
  mathx: "1.0.0"
  textkit: {version: "2.0.0", registry: "file:///path/to/registry"}
lmm:
  registry: file:///tmp/larkin-registry
```

```bash
lmm install --registry file:///tmp/larkin-registry
LMM_REGISTRY=file:///tmp/larkin-registry lmm install
```

本地注册表不需要网络，是测试包或离线构建的推荐方式；它支持与 GitHub 注册表相同的索引
格式、校验和、依赖规则和错误码。

## 8. `.larkin-venv` 目录

### 8.1 布局

包按项目安装到环境目录（默认是项目根下的 `.larkin-venv/`）：

```text
.larkin-venv/
├── packages/
│   ├── mathx/
│   │   ├── larkin-package.json
│   │   └── src/
│   │       ├── mod.lk
│   │       ├── shapes.lk
│   │       └── text.lk
│   └── textkit/
│       └── ...
├── cache/
│   ├── mathx-1.0.0.lm
│   └── textkit-2.0.0.lm
├── packages.json
└── lock
```

* `packages/<name>/` —— `.lm` 归档解包后的内容（清单与 `src/`）；导入解析针对这里。
* `cache/` —— 已下载的 `.lm` 归档，供重复安装与离线使用，避免再次下载。
* `packages.json` —— 已安装状态（第 8.2 节）。
* `lock` —— 串行化并发安装的环境锁文件。

环境是可丢弃的：删除 `.larkin-venv/` 是安全的，下一次安装（或下一次构建/检查/运行声明了
包的项目）会重新创建它。

### 8.2 状态文件（`packages.json`）

```json
{
  "format": "larkin-venv",
  "format_version": 1,
  "packages": {
    "mathx": {
      "version": "1.0.0",
      "sha256": "9f2c…e41a",
      "source": "https://raw.githubusercontent.com/StarShadow114/larkin-packages/main",
      "dependencies": {}
    }
  }
}
```

`format` 为 `"larkin-venv"`，`format_version` 为 `1`。每个已安装的包记录其解析出的精确
`version`、归档 `sha256`、获取来源 `source`（所用注册表 URL 或目录），以及来自清单的
`dependencies`。`lmm list` 读取这个文件；版本与校验和都匹配正是工具链跳过下载的依据。
`packages.json` 损坏会报 **E1206**。

### 8.3 安装、清理与离线使用

`lmm install` 让环境与 `project.yml` 同步：

1. 读取 `packages:`（以及项目的 `lmm` 段、命令行与环境变量覆盖）；
2. 把每个版本要求解析为精确版本：
   * 精确版本直接选定该版本；
   * `*`/`latest` 选择注册表中列出的最新版本；
3. 根据清单传递解析依赖；要求冲突报 **E1204**，依赖环报 **E1205**；
4. 对每个解析出的包：如果相同版本与校验和已经安装且有效，就保留；否则获取归档（来自
   `cache/` 或注册表），校验其 SHA-256、验证并解包到 `packages/<name>/`；
5. 写入 `packages.json`，并**清理** `packages/<name>/` 中不再被项目或其他已安装包需要的
   包。

如果需要无网络工作，请让归档留在 `cache/` 中（或使用本地注册表）。当所有需要的包都已
缓存或已安装时，安装不需要访问网络。下载或校验和失败报 **E1202**，找不到包/版本报
**E1201**，归档无效报 **E1203**，文件系统/锁失败报 **E1206**。

`.larkin-venv/` 不应提交到版本库：新项目的 `.gitignore` 已包含 `.larkin-venv/`，
`larkin fmt` 也会跳过它。

### 8.4 加锁与失败处理

并发安装——包括两个构建或编辑器触发的自动安装——通过 `.larkin-venv/lock` 协调。若进程在
配置的超时（`lmm.timeout`，默认 20 秒）内无法取得锁，会以 **E1206** 失败，消息中包含
路径与原因。安装失败不会改动项目自身文件；环境保持一致，下一次尝试可以重试。

安装过程中产生的错误码会作为普通诊断报告，语言由 `--lang`/`project.yml`/`LARKIN_LANG`
选择，并带有与编译器其他诊断相同的解释与帮助文本（第 12 节）。

## 9. 自动安装与 LSP

通常不需要手动运行 `lmm install`。以下命令会解析声明的包导入，缺失或版本不符的已声明包
会在编译开始前自动触发下载/安装：

* `larkin build`、`larkin run`、`larkin check`、`larkin test`；
* `larkin debug`、`larkin lko`、`larkin nestle`。

自动安装失败时，命令会报告 `E12xx` 诊断，并在导入错误级联之前停止。已按所需版本与校验和
安装好的包会被复用，不需要任何网络访问。

语言服务器的项目索引也会通过同一条自动安装路径确保声明的包就绪，然后把已安装的包源码
扫描为模块命名空间（`src/mod.lk` → `mathx`，`src/shapes.lk` → `mathx::shapes`……）。
因此包导入会参与跨文件诊断与模块限定补全（`mathx::`、`alias::`）。服务器自身的目录扫描
会跳过 `.larkin-venv/` 这类隐藏目录；包模块来自环境目录，而不是项目源码扫描。若编辑器
运行期间安装包失败，包模块就只是缺席，未解析的导入会照常报告。

## 10. 命令参考

### 10.1 全局选项

以下选项可与下面的命令一起使用：

| 选项 | 含义 |
|---|---|
| `--project PATH`、`-C PATH` | 要操作的项目根（默认：当前目录；会自动向上查找最近的 `project.yml`）。 |
| `--registry URL` | 本次调用使用的注册表；覆盖 `LMM_REGISTRY` 与 `lmm.registry`，但会被包级 `registry` 覆盖。普通相对路径相对于当前目录解析。 |
| `--venv PATH` | 本次调用使用的环境目录；覆盖 `LMM_VENV` 与 `lmm.venv`。相对路径相对于当前目录解析。 |
| `--lang en\|zh` | `lmm` 打印诊断所使用的语言。 |
| `--color auto\|always\|never` | 诊断的 ANSI 颜色策略（`NO_COLOR` 也会关闭颜色）。 |
| `--json` | 输出机器可读的 JSON 而不是人类可读文本（`install`、`add`、`remove`、`list`、`search`、`info`、`pack`、`publish`）。 |
| `--token TOKEN` | `lmm publish` 使用的 GitHub API 令牌（默认取 `GITHUB_TOKEN` / `GH_TOKEN` 环境变量）。 |
| `--version` | 打印 `lmm` 版本并退出。 |
| `--help` | 打印 `lmm` 或某条命令的用法（`lmm add --help`）。 |

选项只影响本次调用。修改 `project.yml` 的只有 `lmm add` 与 `lmm remove`（当
`lmm add --registry` 给出的注册表与项目默认注册表不同时，会把它记录到新条目中）；其他
命令不会改动项目文件。

退出状态：成功为 `0`；报告诊断或操作失败为 `1`；用法错误（未知选项，或传给 `lmm add`
的名称/版本要求格式错误）为 `2`。诊断以通常的 `error[E12xx]: …` 格式输出到标准错误。

### 10.2 独立 `lmm` 与 `larkin lmm`

```bash
lmm <command> [arguments] [options]
bin/lmm <command> [arguments] [options]
python3 -m larkin.lmm <command> [arguments] [options]
larkin lmm <command> [arguments] [options]
```

四种形式运行同一个命令行解析器。`larkin lmm` 会把 `lmm` 之后的全部参数原样转交，并同样
响应放在命令之前的 `larkin` 的 `--lang` 与 `--color`。

### 10.3 `lmm install`

```bash
lmm install [--project PATH] [--registry URL] [--venv PATH]
```

让 `.larkin-venv` 与项目的 `packages:` 以及包的传递依赖同步：安装缺失或不符的包，保留
匹配的包，并清理不再需要的包（安装本身失败时不会清理任何包）；更新 `packages.json`。
失败时以 `E12xx` 诊断非零退出。

人类可读输出先为每个新安装或变更的包打印 `installed <name> <version>`，再为每个被移除
的包打印 `pruned <name> <version>`；只有既没有安装也没有清理任何包时才打印
`all packages are up to date`。`--json` 返回已安装列表、已清理列表与完整包映射：

```json
{
  "installed": [{"name": "mathx", "version": "1.0.0"}],
  "pruned": [{"name": "oldpkg", "version": "0.9.0"}],
  "packages": {
    "mathx": {
      "version": "1.0.0",
      "sha256": "…",
      "path": "…/.larkin-venv/packages/mathx",
      "source": "…",
      "dependencies": {}
    }
  }
}
```

手动编辑 `packages:` 之后应运行它；构建前也会自动执行同样的安装操作（自动安装确保声明的
集合；显式的 `lmm install` 与 `lmm remove` 也会清理）。

### 10.4 `lmm add`

```bash
lmm add <name>[@version] [--registry URL]
```

在项目的 `packages:` 段中添加或更新该包，然后安装它。`mathx` 表示要求 `*`；
`mathx@1.0.0` 固定精确版本。`--registry` 选择本次命令使用的注册表；当它与项目默认注册表
不同时，新条目会把它记为包级 `registry`。命令会打印 `added <name> <requirement>` 以及
新安装的包。名称或版本要求格式错误时以状态 `2` 退出；包或版本不在注册表中时报
**E1201** 并以 `1` 退出。

### 10.5 `lmm remove` / `rm` / `uninstall`

```bash
lmm remove <name>
lmm rm <name>
lmm uninstall <name>
```

从 `project.yml` 的 `packages:` 中移除该包，然后同步环境，并清理该包以及不再被任何已声明
包（传递地）需要的依赖。命令打印 `removed <name>`；移除未在 `project.yml` 中声明的包是
错误（退出 `1`）。三种写法是别名。

### 10.6 `lmm list`

```bash
lmm list
```

列出当前安装在 `.larkin-venv` 中的包（来自 `packages.json`），每行一个 `name version`，
按名称排序；没有任何包时打印 `no packages installed`。`--json` 打印
`{"packages": {...}}`，每个包含 version、sha256、path、source 与 dependencies。它是
**本地**命令：不访问注册表、不发网络请求，可离线使用，也可以在项目之外运行（使用默认
环境路径）。查询注册表请用 `lmm search` / `lmm info`。

### 10.7 `lmm search` 与 `lmm info`

```bash
lmm search [query]
lmm info <name>[@version]
```

* `lmm search [query]` 列出注册表索引中名称或描述包含查询串的包（不给查询时列出全部），
  打印 `name latest` 与描述。`--json` 返回 registry 以及包含 name、description、全部
  versions 与 latest 的 `packages` 列表。
* `lmm info mathx` 打印包的 `name`、`description`、`latest`、`versions`、所选版本及其
  `dependencies`；`lmm info mathx@1.0.0` 聚焦该版本。`--json` 以对象形式返回同样的数据。

两者都查询已配置的注册表：注册表或索引无法读取时报 **E1202**，`info` 的目标（或所请求
版本）不存在时报 **E1201**。

### 10.8 `lmm pack`

```bash
lmm pack [path] [-o OUT]
```

把 `path`（默认 `.`）处的包项目打包为确定性的 `.lm` 归档。不带 `-o` 时写到
`<project>/dist/<name>-<version>.lm`；`-o OUT` 指定文件，或指定目录（或以 `/` 结尾的路
径），消息会写到该目录下的 `<name>-<version>.lm`。校验元数据、归档条目与依赖要求
（**E1203**）。不访问注册表。成功时打印 `packed <path>`；`--json` 打印
`{"packed": "<path>"}`。

### 10.9 `lmm publish`

```bash
lmm publish [path] [--file PKG.lm] [--dry-run] [--force] [--token TOKEN] [--registry URL] [-m MESSAGE]
```

把 `path` 处的包——项目目录，或直接给出的 `.lm` 文件——或 `--file` 指定的预构建归档发布
到注册表：校验它，计算 SHA-256，在 `index.json` 中加入其条目，并上传 `.lm` 与更新后的
索引。对 GitHub 注册表，这使用 GitHub API 与 `--token`（或 `GITHUB_TOKEN` / `GH_TOKEN`）
来 fork、建分支、提交并打开 pull request；PR 消息来自 `-m`。`--dry-run` 只做校验，并打印
`dry-run: would publish <name>@<version> to <target>`，不上传。`--force` 允许覆盖已发布的
版本。本地目录/`file://` 注册表会被就地更新并打印 `published <name>@<version> to
<target>`；GitHub 路径打印 `published <name>@<version>` 及 pull request URL。失败分别报
**E1203**（归档无效或发布冲突）、**E1202**（注册表/网络/索引）或 **E1206**（本地写入
失败）。

## 11. 环境变量

| 变量 | 作用 |
|---|---|
| `LMM_REGISTRY` | 注册表 URL 或目录；在既无包级 `registry` 也无 `--registry` 时使用。 |
| `LMM_VENV` | 环境目录；在未给 `--venv` 时使用。 |
| `LMM_TIMEOUT` | 网络与等待锁的超时秒数；覆盖 `lmm.timeout`。 |
| `GITHUB_TOKEN`、`GH_TOKEN` | 未给 `--token` 时 `lmm publish` 使用的 GitHub API 令牌。 |
| `LARKIN_LANG` | 诊断语言，与其他 `larkin` 工具一致（`--lang` 与 `project.yml` 优先）。 |
| `NO_COLOR` | 关闭诊断中的 ANSI 颜色。 |

## 12. 错误码

包管理新增六个错误码，错误码目录从 133 个增至 139 个。带触发示例与修复方式的完整列表
见 [error-codes.md](error-codes.md)：

| 错误码 | 含义 | 典型原因 |
|---|---|---|
| `E1201` | 找不到包或版本 | 版本要求指向注册表中没有的版本，或包名拼错。 |
| `E1202` | 无法获取注册表或包 | 网络/HTTP 失败、`index.json` 无效、归档缺失、SHA-256 不一致。 |
| `E1203` | `.lm` 归档或清单无效，或发布冲突 | ZIP 损坏、清单/名称/版本/格式错误、不安全的归档条目、清单中不支持的依赖、无法打包的包项目（没有 `src/*.lk`、`dependencies:` 含路径/git 条目、输出不可写），或未经 `--force` 发布已存在的版本。 |
| `E1204` | 版本要求冲突 | 两个依赖方要求同一个包的不同版本。 |
| `E1205` | 循环包依赖 | 包之间形成依赖环。 |
| `E1206` | 无法更新 `.larkin-venv`/锁/文件系统 | 环境不可写、等待锁超时、写入失败。 |

典型症状与修复示例：

```yaml
packages:
  mathx: "9.9.9"    # E1201：注册表中没有版本 9.9.9
```

```yaml
packages:
  mathx: "1.0.0"    # 修复：固定一个存在的版本（用 `lmm info mathx` 查看）
```

```bash
lmm install --registry file:///tmp/does-not-exist    # E1202：注册表不可达或无效
```

```bash
lmm install --registry file:///tmp/larkin-registry   # 修复：指向包含有效 index.json 与 packages/ 的目录
```

手工构造、含不安全条目或错误清单的归档会在打包时报 **E1203**；发布已存在的版本也会报
同一个错误码，除非给出 `--force`：

```text
$ lmm pack ../broken-package
error[E1203]: Cannot use package `../broken-package`: ... unsafe entry ...
```

```bash
lmm pack path/to/mathx -o mathx-1.0.0.lm    # 修复：从干净的源码树重新打包
```

`E1204`、`E1205` 与 `E1206` 在解析与安装阶段报告：对齐冲突的版本要求、打破依赖环，或让
环境可写并在锁超时后重试。

## 13. 限制

* **不是系统包管理器。** 包按项目安装到 `.larkin-venv/`；没有全局/用户级包存储，也不会
  在项目之外安装任何东西。
* **版本要求语言很小。** 只支持精确版本与 `*`/`latest`。没有 semver 范围（`^1.2`、
  `>=1.0`），除注册表列出的顺序外没有预发布版本选择规则，也没有回溯求解器；冲突会被
  报告（`E1204`），而不是自动解决。
* **纯索引注册表。** 发布的 `index.json` 被直接信任；SHA-256 可以发现损坏与不一致，但它
  不是签名，不能证明归档由谁发布。发布到 GitHub 注册表需要具有 API 权限的 GitHub 令牌，
  并由维护者合并 pull request。
* **包内不支持源码依赖。** `.lm` 清单只能声明注册表包以及精确/`*` 版本要求；清单中的
  `{path: ...}` 或 `{git: ...}` 依赖不受支持（**E1203**）。项目级的 `dependencies:`
  段是独立的，不受影响。
* **LSP 不做跨模块跳转。** 语言服务器能解析包导入并补全包的导出符号，但 hover 与
  definition 仍是文件内（跨模块跳转尚未实现）。
* **环境可丢弃，且没有独立的锁文件。** 解析出的版本与校验和记录在
  `.larkin-venv/packages.json` 中；如需可复现构建，请在 `project.yml` 中固定精确版本。
* **离线安装需要归档。** 没有网络时，要么使用本地 `file://` 注册表，要么让所需的 `.lm`
  留在环境的 `cache/` 中。

## 14. 另见

* [项目配置](project-config.md) —— `packages:`、`lmm:` 以及 `project.yml` 的其余字段。
* [模块与导入](modules.md) —— 包命名空间、导入形式与类的导出/导入。
* [命令行参考](cli.md) —— `larkin lmm` 与其他子命令。
* [诊断码参考](error-codes.md) —— E1201–E1206 的完整说明。
* [v0.2.4 新特性](version/v0.2.4.md) —— Snapshot 2 发布说明。
* [文档目录](content.md) —— 完整的文档地图。
