# Diagnostic snapshot harness

One trigger program per diagnostic code in `tests/diag/cases/<CODE>.lk`. The
harness renders the diagnostic in English and Chinese with colour off, compares
the normalised output with `tests/diag/snapshots/{en,zh}/<CODE>.txt`, and asserts
wording-independent structural properties.

```sh
python3 ci/update-snapshots.py                 # write/refresh all snapshots
python3 ci/update-snapshots.py --check         # verify, exit 1 on any drift
python3 ci/update-snapshots.py --lang zh       # one language only
python3 ci/update-snapshots.py E3004 R0002     # selected codes only
python3 -m unittest tests.diag.test_diagnostics -v
```

Both tools share `tests/diag/_runner.py`, so a regenerated snapshot is by
construction the output the tests compare against. The suite skips (does not
fail) when the snapshots have not been generated yet.

## How a case is driven

`_runner.py` materialises each case in a fresh temporary directory and executes
the real CLI: `python3 -m larkin check|run|build --color never --lang <en|zh>
<target>`, capturing **stderr** (diagnostics always go to stderr). The
temporary directory lives outside the repository, so the repository
`project.yml` cannot leak into single-file checks.

The first lines of a case file may carry directives (they are `//` comments, so
they do not change the program):

| Directive | Meaning |
|---|---|
| `// @mode: check\|run\|build` | Which CLI command to drive (default: `check`, `run` for `R*` codes). |
| `// @project.yml: <one line>` | Project mode: the value (with `\n` escapes) becomes `project.yml`, the case becomes `src/main.lk`, and the CLI runs on the directory. |
| `// @no-project.yml` | Project mode without a `project.yml` (E0601). |
| `// @setup: stale-lock\|live-lock\|corrupt-manifest\|format-mismatch` | Prepare the incremental cache before a `build` (cache diagnostics). |
| `// @setup: lmm-empty\|lmm-conflict\|lmm-cycle\|lmm-bad-archive\|lmm-blocked-venv` | Prepare a local registry/blocked environment for the LMM diagnostics (E1201–E1206); `{{PROJECT}}` in `@project.yml` expands to the temporary project directory. |

A case that needs extra modules ships **companion files** named
`<CODE>__<segments joined by __>.lk`: `E5002__util__math.lk` is written to
`util/math.lk` next to the entry file. Companion files are not cases; only
`<CODE>.lk` is discovered.

## Output normalisation

* CRLF/CR are converted to `\n`, trailing whitespace is stripped.
* In project mode the temporary directory becomes `<project>`.
* In single-file mode the entry file becomes `<file>` and other files below the
  temporary directory become `<tmp>/...`.
* Process ids in cache diagnostics (`PID 12345`) become `PID <pid>` so E0610
  and W0610 snapshots are deterministic.

## Fixtures with special handling

* **R0004** (stack overflow) is executed in-process with
  `VM.max_call_depth = 8` so the rendered stack trace stays small and the
  snapshot stays reviewable. Every other runtime case is driven through
  `larkin run`.
* **E0501** (circular import): the chain is reported once, on the import that
  closes the cycle (`a -> b -> a`), with no trailing cascade diagnostics.
* **E0601** has no `project.yml`, so the renderer has no source excerpt (no
  `-->`/caret). `StructureTests.SOURCE_LESS_CODES` documents this.
* **E1002** is triggered by a top-level expression statement
  (`println("x")`): module-level `let`/`mut` are now legal, so the case uses a
  call expression at module scope.
* **E1013** / **E1014** use the smallest malformed prefix that the parser
  reports directly: an attribute immediately followed by the `import` keyword
  (`@import util::math`; E1013, and the malformed attribute is discarded while
  the import is parsed) and a directive argument without `key:` (E1014).
* **E1015** uses `export fn match() -> Void {}` (a keyword where a function
  name is required) to avoid unrelated cascades.
* **E3021** uses an enum name in struct-literal position (`Color { ... }`);
  primitive type keywords such as `Int { ... }` are rejected earlier as E1003.
* **E3002** uses mixed `Int`/`Float` arithmetic (`1 + 1.5`); assignment of `Int`
  to a `Float` binding is E3001 in v0.1.
* **E3017** uses `str(nil)` so the `nil` has no expected type in context.
* **E3013** uses an untyped parameter (`fn f(x)`) instead of a generic function
  whose type parameter only appears in the return type (that shape also trips
  E3026 in v0.1).
* **E5001** is reported twice (module discovery and the checker) for an
  unresolved import; the snapshot records both, and the first block is the
  discovery diagnostic.
* **W0611 / W0612 / E0610 / W0610** are cache diagnostics and therefore need
  `build` mode plus `@setup`; `E0611`, `E0602`–`E0605` and `W0601` use project
  mode with an inline `project.yml`.
* **E0201** case files carry a `head_define::test = <True>` header and use
  `@mode: run`: the preprocessor removes the `#let` line before parsing, so the
  excerpt still shows the original header line.
* **E0801** (lazy cycle) is a runtime diagnostic, so it uses `@mode: run`.

## Coverage

The catalogue in `messages/en.yml` contains 118 codes. 109 have a case here; the
remaining nine are listed in `UNREACHABLE` inside
`tests/diag/test_diagnostics.py` with a reason and are documented as
reserved/not reachable in `docs/{en,zh}/error-codes.md`:

| Code | Why it cannot be triggered in v0.1 |
|---|---|
| E2008 | `return` outside a function: only declarations exist at module top level; the parser reports a stray top-level `return` as E1002, so the checker's `fn_ctx is None` branch is unreachable. Reserved for module-level statements. |
| E5005 | invalid module path: malformed imports become parser E1006 or E5001; no code path emits E5005. Reserved. |
| E5006 | ambiguous import: duplicate bindings are reported as E5003; there is no ambiguity diagnostic yet. Reserved. |
| E5007 | private import: importing a non-exported item reports E2013 at the import site; E5007 is not emitted. Reserved. |

## Case catalogue

Severity: `error` / `warning` / `runtime`. Titles are the message-table summaries
(placeholders kept verbatim).

### Lexical errors (E0xxx)

| Code | Sev | English | 中文 | Trigger |
|---|---|---|---|---|
| E0001 | error | Unexpected character `{ch}` | 无法识别的字符 `{ch}` | stray `§` before a valid `main` |
| E0002 | error | Unterminated string literal | 字符串字面量未闭合 | `"oops` closed by the newline |
| E0003 | error | Invalid escape sequence | 无效的转义序列 | `"\q"` |
| E0004 | error | Invalid character literal | 无效的字符字面量 | `'ab'` |
| E0005 | error | Malformed numeric literal | 数字字面量格式错误 | `1__000` |
| E0006 | error | Unterminated block comment | 块注释未闭合 | `/*` never closed |
| E0007 | error | Integer literal out of range: `{value}` | 整数字面量超出范围：`{value}` | `9223372036854775808` |
| E0008 | error | Invalid unicode escape | 无效的 Unicode 转义 | `"\u{110000}"` |
| E0009 | error | Non-ASCII identifier `{name}` | 标识符包含非 ASCII 字符：`{name}` | `export fn 数量()` |

### Syntax errors (E1xxx)

| Code | Sev | English | 中文 | Trigger |
|---|---|---|---|---|
| E1001 | error | Expected {expected}, found {found} | 期望 {expected}，实际遇到 {found} | missing `)` in a parameter list |
| E1002 | error | Unexpected {found} | 意外的 {found} | top-level statement `let x = 1` |
| E1003 | error | Expected an expression, found {found} | 期望表达式，实际遇到 {found} | `let _x =` before `}` |
| E1004 | error | Expected a type, found {found} | 期望类型，实际遇到 {found} | `let _n: = 1` |
| E1005 | error | Expected a pattern, found {found} | 期望模式，实际遇到 {found} | match arm starts with `=>` |
| E1006 | error | Expected an identifier, found {found} | 期望标识符，实际遇到 {found} | trait method `fn (x: Int)` |
| E1007 | error | Unclosed delimiter `{ch}` | 定界符 `{ch}` 未闭合 | `main` body never closed |
| E1008 | error | Mismatched closing delimiter: expected `{expected}`, found `{found}` | 结束定界符不匹配：期望 `{expected}`，实际遇到 `{found}` | `[1, 2)` |
| E1009 | error | Multiple statements on one line need `;` | 同一行写多条语句需要 `;` | two `let`s on one line |
| E1010 | error | Invalid assignment target | 无效的赋值目标 | `1 = 2` |
| E1011 | error | Expected a function body | 期望函数体 | `export fn answer() -> Int` without body |
| E1012 | error | Invalid generic parameter list | 无效的泛型参数列表 | `fn f[T, T]` |
| E1013 | error | Invalid attribute `{name}` | 无效的属性 `{name}` | `@import` (attribute named by a keyword, then discarded) |
| E1014 | error | Invalid compiler directive `{name}` | 无效的编译器指令 `{name}` | `#cfg(target: "linux", linux)` |
| E1015 | error | Keyword `{name}` used as an identifier | 关键字 `{name}` 被用作标识符 | `export fn match()` |
| E1016 | error | `else` without a matching `if` | `else` 没有对应的 `if` | stray `else { }` in `main` |

### Name resolution errors (E2xxx)

| Code | Sev | English | 中文 | Trigger |
|---|---|---|---|---|
| E2001 | error | Undefined variable `{name}` | 未定义的变量 `{name}` | `count` used before any declaration |
| E2002 | error | Undefined function `{name}` | 未定义的函数 `{name}` | call to `greet()` |
| E2003 | error | Undefined type `{name}` | 未定义的类型 `{name}` | `let _p: Point` with no `Point` |
| E2004 | error | Duplicate definition of `{name}` | 重复定义 `{name}` | two `export fn helper` |
| E2005 | error | Cannot assign to immutable binding `{name}` | 不能给不可变绑定 `{name}` 赋值 | assign to a `let` binding |
| E2006 | error | `break` outside of a loop | `break` 不在循环中 | `break` in `main` |
| E2007 | error | `continue` outside of a loop | `continue` 不在循环中 | `continue` in `main` |
| E2008 | error | `return` outside of a function | `return` 不在函数中 | (unreachable in v0.1, no case) |
| E2009 | error | Unknown field `{field}` | 未知的字段 `{field}` | `p.z` |
| E2010 | error | Missing field `{field}` in struct literal | 结构体字面量缺少字段 `{field}` | `Point { x: 1 }` without `y` |
| E2011 | error | Duplicate field `{field}` in struct literal | 结构体字面量中字段 `{field}` 重复 | `Point { x: 1, x: 2 }` |
| E2012 | error | Unknown enum variant `{name}` | 未知的枚举变体 `{name}` | `Color::Blue` |
| E0201 | error | No entry function (test file) | 测试文件没有入口函数 | `head_define::test` file with `@test` only |
| E0501 | error | Circular import: `{chain}` | 循环导入：`{chain}` | `main` -> `a` -> `b` -> `a` |
| E0502 | error | Module `{module}` not found | 找不到模块 `{module}` | `import nope::missing` |
| E0503 | error | `{name}` is not exported by `{module}` | `{module}` 未导出 `{name}` | `import { helper } from util::math` |
| E0504 | error | Conflicting import name `{name}` | 导入名冲突：`{name}` | two imports binding `abs` |
| E0701 | error | Malformed header definition | 头定义语法错误 | `#let broken` |
| E0702 | error | Invalid value for header definition `{path}` | 头定义 `{path}` 的值无效 | `#let ~:head_define::test = <1>` |
| E0710 | error | Undeclared type subcategory `{name}` | 未声明的类型子类别 `{name}` | `Foo::Bar` without `impl Foo::Bar` |
| E0711 | error | Cannot implicitly convert `{found}` to `{expected}` | 不能把 `{found}` 隐式转换为 `{expected}` | `let signed: Int::Signed = plain` |
| E0801 | error | Lazy initialization cycle: `{chain}` | 惰性初始化循环依赖：`{chain}` | `lazy let a = b; lazy let b = a` |
| E0802 | error | `lazy` cannot modify `{target}` | `lazy` 不能修饰 `{target}` | `lazy struct Foo` |
| E1201 | error | Package `{name}` ({requirement}) not found | 找不到包 `{name}`（{requirement}） | `packages: {nope: "1.0.0"}` with an empty registry |
| E1202 | error | Cannot fetch `{name}`: {reason} | 无法获取 `{name}`：{reason} | registry directory missing its `index.json` |
| E1203 | error | Cannot use package `{path}`: {reason} | 无法使用包 `{path}`：{reason} | index points at a file that is not a valid `.lm` ZIP |
| E1204 | error | Conflicting requirements for `{name}`: need `{requirement}`, selected `{selected}` | 对 `{name}` 的版本要求冲突：需要 `{requirement}`，已选 `{selected}` | `app1 -> base 1.0.0`, `app2 -> base 2.0.0` |
| E1205 | error | Circular package dependency: {chain} | 包依赖循环：{chain} | `a -> b -> a` |
| E1206 | error | Cannot update `{path}`: {reason} | 无法更新 `{path}`：{reason} | `lmm.venv` points at an existing regular file |
| E2014 | error | Duplicate parameter `{name}` | 参数 `{name}` 重复 | `fn add(a: Int, a: Int)` |
| E2015 | error | Unresolved method `{name}` | 无法解析方法 `{name}` | `p.sum()` without `impl` |
| E2016 | error | Missing `fn main()` | 缺少 `fn main()` | project mode, entry has only `export fn helper` |
| E2017 | error | `self` used outside a method | `self` 用在方法之外 | `self.x` in a free function |
| E2019 | error | `guard` else block must exit | `guard` 的 else 块必须退出 | `guard cond else { println("x") }` |
| E2020 | error | `defer` body cannot use `{keyword}` | `defer` 体内不能使用 `{keyword}` | `defer { return }` |
| E2021 | error | `{class}::{name}` is an instance method and needs a receiver | `{class}::{name}` 是实例方法，需要接收者 | `Counter::inc()` on a self-using method |
| E2022 | error | `together` requires at least two `share` contributions | `together` 至少需要两个 `share` 项 | `together { share 1 }` |
| E2023 | error | `share` must be a direct statement of a `together` block | `share` 必须是 `together` 块的直接语句 | top-level `share` |
| E2024 | error | `{name}` is a team and cannot be used as a value | `{name}` 是 team，不能用作值 | `Tools(1)` / `let x: Tools` |

### Type errors (E3xxx)

| Code | Sev | English | 中文 | Trigger |
|---|---|---|---|---|
| E3001 | error | Type mismatch: expected `{expected}`, found `{found}` | 类型不匹配：期望 `{expected}`，实际为 `{found}` | `let _count: Int = "three"` |
| E3002 | error | No implicit numeric conversion: expected `{expected}`, found `{found}` | 没有隐式的数值转换：期望 `{expected}`，实际为 `{found}` | `1 + 1.5` |
| E3003 | error | Operator `{op}` cannot be applied here | 运算符 `{op}` 不能用于这里 | `"a" - "b"` |
| E3004 | error | Condition must be `Bool`, found `{found}` | 条件必须是 `Bool`，实际为 `{found}` | `if 1 { }` |
| E3005 | error | Wrong number of arguments: expected {n} | 参数个数错误：期望 {n} 个 | `add(1)` |
| E3006 | error | Argument type mismatch: expected `{expected}`, found `{found}` | 参数类型不匹配：期望 `{expected}`，实际为 `{found}` | `add(1, "two")` |
| E3007 | error | Value of type `{found}` is not callable | 类型 `{found}` 的值不可调用 | `x()` where `x: Int` |
| E3008 | error | Value of type `{found}` cannot be indexed | 类型 `{found}` 的值不能索引 | `n[0]` where `n: Int` |
| E3009 | error | Index must be `Int`, found `{found}` | 索引必须是 `Int`，实际为 `{found}` | `xs["0"]` |
| E3010 | error | `if` branches have incompatible types: expected `{expected}`, found `{found}` | `if` 各分支类型不兼容：期望 `{expected}`，实际为 `{found}` | `if true { 1 } else { "one" }` |
| E3011 | error | Match arms have incompatible types: expected `{expected}`, found `{found}` | match 各分支类型不兼容：期望 `{expected}`，实际为 `{found}` | arms returning `Str` and `Int` |
| E3012 | error | Non-exhaustive match | match 未覆盖所有情况 | `match true { false => ... }` |
| E3013 | error | Type annotation required | 需要类型标注 | untyped parameter `fn f(x)` |
| E3014 | error | Reassignment type mismatch: expected `{expected}`, found `{found}` | 重新赋值的类型不匹配：期望 `{expected}`，实际为 `{found}` | `let mut x = 1; x = "one"` |
| E3015 | error | Return type mismatch: expected `{expected}`, found `{found}` | 返回类型不匹配：期望 `{expected}`，实际为 `{found}` | `fn answer() -> Int { "forty-two" }` |
| E3016 | error | Wrong number of generic arguments: expected {n} | 泛型实参个数错误：期望 {n} 个 | `Pair[Int]` for a two-parameter struct |
| E3017 | error | `nil` requires an optional type, found `{found}` | `nil` 需要可选类型，实际为 `{found}` | `str(nil)` |
| E3018 | error | Cannot unwrap a non-optional value of type `{found}` | 不能解包非可选类型的值 `{found}` | `x!` where `x: Int` |
| E3019 | error | Trait method `{name}` is not implemented | 特质方法 `{name}` 未实现 | empty `impl Shape for Square` |
| E3020 | error | Trait `{name}` cannot be used as a type | 特质 `{name}` 不能用作类型 | `fn total(s: Shape)` |
| E3021 | error | `{name}` is not a struct | `{name}` 不是结构体 | enum name in struct-literal position |
| E3022 | error | Invalid cast | 无效的类型转换 | `"42" as Int` |
| E3023 | error | Empty array literal needs a type annotation | 空数组字面量需要类型标注 | `let _items = []` |
| E3024 | error | Pattern type mismatch: expected `{expected}`, found `{found}` | 模式类型不匹配：期望 `{expected}`，实际为 `{found}` | `"one"` pattern against `Int` |
| E3025 | error | Cannot implement a trait for a foreign type `{name}` | 不能为外部类型 `{name}` 实现特质 | `impl Shape for Int` |
| E3026 | error | Missing return value: expected `{expected}` | 缺少返回值：期望 `{expected}` | `fn answer() -> Int { }` |
| E3027 | error | Unsupported feature | 不支持的特性 | trait bounds, lambdas, closures, prefix `&x` |
| E3028 | error | Runtime type test is not supported for `{type}` | 运行时类型判断不支持 `{type}` | `value is Char`, `value as? Int?` |
| E3029 | error | Tuple index `{index}` is out of range for `{type}` | 元组索引 `{index}` 超出 `{type}` 的范围 | `pair.2` on `(Int, Int)` |

### Module errors (E5xxx)

| Code | Sev | English | 中文 | Trigger |
|---|---|---|---|---|
| W0701 | warning | Duplicate header definition `{path}` | 头定义重复：`{path}` | two identical `#let` keys |
| W0702 | warning | Unrecognized header key `{path}` | 未识别的头定义键 `{path}` | `head_define::tset` |
| E5005 | error | Invalid module path `{path}` | 无效的模块路径 `{path}` | (unreachable in v0.1, no case) |
| E5006 | error | Ambiguous import `{name}` | 导入的 `{name}` 有歧义 | (unreachable in v0.1, no case) |
| E5007 | error | Cannot import private item `{name}` | 不能导入私有条目 `{name}` | (unreachable in v0.1, no case) |

### Configuration and cache (E06xx / W06xx)

| Code | Sev | English | 中文 | Trigger |
|---|---|---|---|---|
| E0601 | error | `project.yml` not found at `{path}` | 在 `{path}` 找不到 `project.yml` | `@no-project.yml` |
| E0602 | error | Config path `{path}` expects {expected}, found {actual} | 配置项 `{path}` 期望 {expected}，实际为 {actual} | `incremental.enabled: 'yes'` |
| E0603 | error | Invalid value for config path `{path}` | 配置项 `{path}` 的值无效 | `compiler.target: wasm` |
| E0604 | error | Entry file `{path}` does not exist | 入口文件 `{path}` 不存在 | `entry: src/app.lk` |
| E0605 | error | Invalid output path `{path}` | 输出路径 `{path}` 无效 | `output: ../build/app` |
| E0610 | error | Cache lock timeout after {timeout} ms (held by PID {pid}) | 缓存锁在 {timeout} 毫秒后超时（持有者 PID {pid}） | live child process holds the lock, `lock_timeout_ms: 1` |
| E0611 | error | Invalid YAML in {path} at line {line}:{col}: {message} | YAML 语法错误：{path} 第 {line} 行第 {col} 列：{message} | mapping entry without `:` |
| W0601 | warning | Unknown field `{path}` in project.yml | project.yml 中存在未知字段 `{path}` | `comppiler:` typo |
| W0602 | warning | Unknown attribute `{name}` | 未知属性 `{name}` | `@fastest` |
| W0603 | warning | Unknown compiler directive `{name}` | 未知的编译器指令 `{name}` | `#feature(experimental: true)` |
| W0610 | warning | Removed stale cache lock left by PID {pid} | 已清理 PID {pid} 遗留的过期缓存锁 | lock owned by an exited process |
| W0611 | warning | Corrupted cache entry `{path}`; recompiling | 缓存条目 `{path}` 已损坏；正在重新编译 | truncated `manifest.json`, then rebuild |
| W0612 | warning | Cache format mismatch; rebuilding from scratch | 缓存格式不匹配；从头重新构建 | manifest with `format: 999` |

### Warnings (W0xxx)

| Code | Sev | English | 中文 | Trigger |
|---|---|---|---|---|
| W0001 | warning | Unused variable `{name}` | 未使用的变量 `{name}` | `let unused = 1` |
| W0002 | warning | Unused import `{name}` | 未使用的导入 `{name}` | `import util::math` never used |
| W0003 | warning | Unreachable code | 不可达代码 | statement after `return` |
| W0004 | warning | Unnecessary `mut` on `{name}` | `{name}` 上的 `mut` 是多余的 | `let mut total` never assigned |
| W0005 | warning | Variable `{name}` shadows an earlier binding | 变量 `{name}` 遮蔽了先前的绑定 | second `let x` |
| W0006 | warning | `{name}` is deprecated | `{name}` 已废弃 | call to `@deprecated fn total` |
| W0007 | warning | Unused private function `{name}` | 未使用的私有函数 `{name}` | `fn helper` never called |
| W0008 | warning | Unused parameter `{name}` | 未使用的参数 `{name}` | parameter `event` never read |

### Runtime errors (R0xxx)

| Code | Sev | English | 中文 | Trigger |
|---|---|---|---|---|
| R0001 | runtime | Unwrapped `nil` optional | 解包了值为 `nil` 的可选类型 | `maybe!` where `maybe = nil` |
| R0002 | runtime | Index {index} out of bounds for length {len} | 索引 {index} 超出长度 {len} 的范围 | `xs[3]` for a length-3 array |
| R0003 | runtime | Division by zero | 除以零 | `10 / 0` |
| R0004 | runtime | Stack overflow | 调用栈溢出 | recursion without a base case (in-process, depth 8) |
| R0005 | runtime | Assertion failed: {msg} | 断言失败：{msg} | `assert(2 + 2 == 5, ...)` |
| R0006 | runtime | Panic: {msg} | panic：{msg} | `panic("...")` |
| R0007 | runtime | Invalid slice bounds: {start}..{end} for length {len} | 切片边界无效：{start}..{end}，长度为 {len} | `xs[2..1]` |
| R0008 | runtime | Dynamic type error: {msg} | 动态类型错误：{msg} | `2 ** -1` (negative Int exponent) |

## Adding or changing a case

1. Add/modify `cases/<CODE>.lk` (and companions / directives if needed).
2. Run `python3 ci/update-snapshots.py` (or with `--check` first).
3. Review the generated snapshot diff; the snapshot is the review artefact.
4. Run `python3 -m unittest tests.diag.test_diagnostics -v`.

If a code genuinely cannot be produced, add it to `UNREACHABLE` in
`tests/diag/test_diagnostics.py` with a reason; the catalogue test fails until
the case set, the message catalog and that dictionary agree.
