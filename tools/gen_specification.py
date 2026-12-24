#!/usr/bin/env python3
"""Generate the bilingual ISO/IEC-style Larkin Language Specification.

Both documents are built from one section skeleton, so the heading-level
sequence is identical in English and Chinese (required by tools/check-docs.py).
Run from anywhere: ``python3 tools/gen_specification.py``.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# (level, en_title, en_body, zh_title, zh_body)
S: list[tuple[int, str, str, str, str]] = []


def sec(level: int, en: str, body_en: str, zh: str, body_zh: str) -> None:
    S.append((level, en, body_en.strip("\n"), zh, body_zh.strip("\n")))


sec(1,
    "Larkin Language Specification",
    """
**Reference**: LK-SPEC-0.2.5. **Edition**: 0.2.5.
**Status**: normative specification of the language, toolchain and runtime.

This document is the standards-style rewrite of the Larkin documentation. It
states requirements on implementations and on programs using the vocabulary of
ISO/IEC directives: **shall** denotes a requirement, **should** a
recommendation, **may** a permission, and **can** a possibility. The guides
under `docs/en/` remain informative companion material; where a guide and this
specification differ, this specification is authoritative.
""",
    "Larkin 语言规范",
    """
**编号**：LK-SPEC-0.2.5。**版本**：0.2.5。
**状态**：语言、工具链与运行时的规范性规范。

本文档是 Larkin 文档体系的标准体例重写，采用 ISO/IEC  directives 的用语规定实现与
程序的要求：**应**表示要求，**宜**表示推荐，**可**表示允许，**能**表示可能性。
`docs/zh/` 下的指南仍为资料性配套材料；指南与本文档不一致时，以本文档为准。
""")

sec(2,
    "Foreword",
    """
Larkin is a statically typed, systems-oriented programming language with
optional type annotations, expression-oriented syntax, first-class incremental
compilation, bilingual diagnostics and a self-hosted bytecode virtual machine.

The reference implementation is written in Python 3.12 using only the standard
library. It chooses implementation route A (a deterministic bytecode VM) and
does not depend on LLVM, a C toolchain or a JIT. The `native` build target
produces a self-contained Python zipapp embedding the VM, the bytecode and the
message tables; it is not machine code. This edition is the formal 0.2.5
release, the final one of the Python / route A line; the clauses below remain
the normative description of the language that the subsequent C/C++ compiler
line shall keep compatible.

This edition incorporates, by normative reference, all language batches up to
v0.2.4 and the two v0.2.5 snapshots: cross-module language-server navigation,
the configuration DSL, the standard-library YAML and network extensions,
multithreading enhancements, task-based asynchronous execution, the deterministic
scheduler, and the two conformance example projects, and the v0.2.5-PreRelease1 language
extensions (string interpolation, default arguments, trait bounds, `const` /
`static` storage, `switch` and typed empty arrays).
""",
    "前言",
    """
Larkin 是一门静态类型、面向系统编程的语言，具备可选类型标注、表达式化语法、
一等公民式增量编译、双语诊断与自托管字节码虚拟机。

参考实现使用 Python 3.12 编写，仅依赖标准库。它选择实现路线 A（确定性字节码 VM），
不依赖 LLVM、C 工具链或 JIT。`native` 构建目标产出的是内嵌 VM、字节码与消息表的
自包含 Python zipapp，并非机器码。本版是 0.2.5 正式版，也是 Python / 路线 A 这条线
的最后一版；以下条款仍是后续 C/C++ 编译器线必须保持兼容的语言规范性描述。

本版以规范性引用方式纳入 v0.2.4 之前的全部语言批次以及 v0.2.5 的两个快照：
跨模块语言服务器导航、配置 DSL、标准库 YAML 与网络扩展、多线程增强、基于任务的
异步执行、确定性调度器、两个一致性示例项目，以及 v0.2.5-PreRelease1 的语言扩展
（字符串插值、默认参数、特质约束、`const` / `static` 存储期、`switch` 与带类型空数组）。
""")

sec(2,
    "Introduction",
    """
The specification is organised as numbered clauses followed by annexes. Clauses
1 to 4 establish scope, references, terminology and conformance. Clauses 5 to 13
define the language proper. Clauses 14 to 18 define concurrency, configuration,
diagnostics, the VirtualASM interface and the normative standard-library module
set. Annex A is a normative grammar summary; Annex B is a normative diagnostic
code-range table; Annexes C and D are informative.

Requirements on an **implementation** are stated as "the implementation shall";
requirements on a **program** are stated as "a program shall" or by defining a
construct as ill-formed. Diagnostic codes cited in parentheses are normative
references to the message tables in `messages/en.yml` and `messages/zh.yml`.
""",
    "引言",
    """
本规范由编号条款与附录组成。第 1 至 4 章规定范围、引用文件、术语与符合性；
第 5 至 13 章定义语言本体；第 14 至 18 章定义并发、配置、诊断、VirtualASM
接口与规范性标准库模块集合。附录 A 为规范性语法摘要，附录 B 为规范性诊断码
区间表，附录 C 与 D 为资料性附录。

对**实现**的要求表述为"实现应"；对**程序**的要求表述为"程序应"，或将某构造
定义为非良构。括号中引用的诊断码是对 `messages/en.yml` 与 `messages/zh.yml`
消息表的规范性引用。
""")

# ---------------------------------------------------------------- clauses
sec(2, "1 Scope", """
This specification defines:

* the lexical grammar, type system, expressions, statements, declarations,
  patterns, generics, error handling, memory model and ownership rules of the
  Larkin programming language;
* the semantics of threads, mutexes, channels, atomics, task-based asynchronous
  execution and the deterministic scheduler;
* the Larkin configuration DSL and the `larkin config` command;
* the diagnostics model, incremental compilation model, VirtualASM interface and
  the normative set of standard-library modules.

This specification does not define machine-code native compilation, dynamic
trait objects, method or function overloading, generic classes, named
arguments, `unsafe` blocks or implicit numeric conversions. These are outside
the scope of this edition and are listed as intentional limitations in
`faq.md`. Clause 19 defines trait bounds, `where` clauses, string
interpolation and default arguments.
""", "1 范围", """
本规范规定：

* Larkin 语言的词法、类型系统、表达式、语句、声明、模式、泛型、错误处理、
  内存模型与所有权规则；
* 线程、互斥锁、通道、原子量、基于任务的异步执行与确定性调度器的语义；
* Larkin 配置 DSL 与 `larkin config` 命令；
* 诊断模型、增量编译模型、VirtualASM 接口以及标准库模块的规范性集合。

本规范不规定机器码原生编译、动态 trait 对象、方法或函数重载、泛型类、具名参数、
`unsafe` 块与隐式数值转换。上述内容不在本版范围内，并在 `faq.md` 中列为有意
保留的限制；第 19 章规定特质约束、`where` 子句、字符串插值与默认参数。
""")

sec(2, "2 Normative references", """
The following documents are indispensable for the application of this
specification. For dated references, only the edition cited applies.

* `docs/ARCHITECTURE.md` — compiler pipeline, AST annotations, bytecode ISA,
  module graph and error-code catalog.
* `VASM_SPEC.md` — VirtualASM instruction set, registers, interrupts and
  VASM2xx error codes.
* `messages/en.yml`, `messages/zh.yml` — normative diagnostic text for all 155
  codes.
* `docs/en/language-reference.md`, `docs/en/type-system.md`,
  `docs/en/generics.md`, `docs/en/brackets.md`, `docs/en/modules.md` —
  informative guides describing the constructs specified here.
* `docs/en/version/v0.2.4.md`, `docs/en/version/v0.2.5.md` — edition history.

Where a normative reference and an informative guide disagree, the normative
reference shall prevail.
""", "2 规范性引用文件", """
下列文件对于本规范的应用必不可少。注日期的引用仅适用所注版本。

* `docs/ARCHITECTURE.md` —— 编译器流水线、AST 标注、字节码 ISA、模块图与错误码目录。
* `VASM_SPEC.md` —— VirtualASM 指令集、寄存器、中断与 VASM2xx 错误码。
* `messages/en.yml`、`messages/zh.yml` —— 全部 155 个码的规范性诊断文本。
* `docs/zh/language-reference.md`、`docs/zh/type-system.md`、
  `docs/zh/generics.md`、`docs/zh/brackets.md`、`docs/zh/modules.md` ——
  描述本规范所定义构造的资料性指南。
* `docs/zh/version/v0.2.4.md`、`docs/zh/version/v0.2.5.md` —— 版本沿革。

规范性引用与资料性指南不一致时，应以规范性引用为准。
""")

sec(2, "3 Terms, definitions and notation", "", "3 术语、定义与记法", "")

sec(3, "3.1 Terms and definitions", """
For the purposes of this specification, the following terms apply.

**unit** — one source module compiled to one serialisable bytecode unit.
**bundle** — the linked set of units executed by the VM.
**interface hash** — the digest of a unit's exported surface used in cache keys.
**managed pointer** — a VM-managed `&T` value created by `&x` or `&mut x`.
**borrow** — a statically tracked alias of a local binding, released at the
closing brace of its checker scope.
**task** — an admitted unit of asynchronous work represented by an `Int` handle.
**future** — the result cell of one task.
**tick** — one indivisible step of the deterministic scheduler.
**diagnostic** — an error, warning or runtime message identified by a code.
""", "3.1 术语和定义", """
本规范适用下列术语。

**单元（unit）** —— 编译为一个可序列化字节码单元的单个源码模块。
**束（bundle）** —— 由 VM 执行的一组已链接单元。
**接口哈希（interface hash）** —— 缓存键中使用的单元导出面摘要。
**托管指针（managed pointer）** —— 由 `&x` 或 `&mut x` 创建的 VM 托管 `&T` 值。
**借用（borrow）** —— 静态追踪的局部绑定别名，在其检查器作用域的右花括号处释放。
**任务（task）** —— 以 `Int` 句柄表示的一项已受理异步工作。
**future** —— 单个任务的结果单元。
**拍（tick）** —— 确定性调度器的一个不可分割步。
**诊断（diagnostic）** —— 由码标识的错误、警告或运行时消息。
""")

sec(3, "3.2 Notation", """
Syntax is described with a BNF-like notation in Annex A. Terminal tokens are
written in their source spelling; non-terminals in lower case; `|` separates
alternatives; `[ ]` denotes an optional element; `{ }` denotes repetition; and
`( )` groups elements. Code examples use `larkin` fenced blocks and are
illustrative, not exhaustive.

Source positions are 1-based line and column pairs. Diagnostic codes use the
form `E1234` (compile-time error), `W1234` (warning) and `R1234` (runtime
error), with `VASM2xx` reserved for the VirtualASM machine.
""", "3.2 记法", """
附录 A 采用类 BNF 记法描述语法：终结符以源码拼写表示，非终结符用小写，
`|` 分隔备选，`[ ]` 表示可选，`{ }` 表示重复，`( )` 用于分组。代码示例使用
`larkin` 代码围栏，仅作说明，不作穷尽列举。

源码位置为从 1 开始的行列对。诊断码采用 `E1234`（编译期错误）、`W1234`（警告）
与 `R1234`（运行时错误）形式，`VASM2xx` 保留给 VirtualASM 机器。
""")

sec(3, "3.3 Conformance keywords", """
The keywords **shall**, **shall not**, **should**, **should not**, **may** and
**can** shall be interpreted as in ISO/IEC directives: requirement, prohibition,
recommendation, discouraged practice, permission and possibility respectively.
The Chinese equivalents are 应、不应、宜、不宜、可、能. A clause worded as a
definition of semantics states a requirement without repeating "shall".
""", "3.3 符合性用语", """
**应**、**不应**、**宜**、**不宜**、**可**、**能**应按 ISO/IEC  directives 解释为
要求、禁止、推荐、不推荐做法、允许与可能性；对应英文为 shall、shall not、should、
should not、may、can。以语义定义方式表述的条款即使未重复"应"字，仍构成要求。
""")

sec(2, "4 Conformance", "", "4 符合性", "")

sec(3, "4.1 Implementation conformance", """
A conforming implementation shall:

* accept every program that is well-formed under clauses 5 to 15 and produce the
  observable behaviour defined there;
* emit a diagnostic with the normative code for every ill-formed program, in the
  language selected by `lang`, `--lang` or `LARKIN_LANG`;
* implement the bytecode ISA of `docs/ARCHITECTURE.md`, including `MAKE_CLOSURE`
  (opcode 81, 82 opcodes in total);
* provide `build`, `run`, `check`, `fmt`, `test`, `task`, `config`, `lsp`,
  `lmm`, `debug`, `lko`, `nestle`, `decompile`, `dump-tokens`, `dump-ast` and
  `new` subcommands;
* keep the compiler version in the incremental cache key, so a version bump
  invalidates cached units once.

An implementation may offer additional standard-library modules, editor support
or optimisations, provided they do not change the semantics of well-formed
programs.
""", "4.1 实现符合性", """
符合本规范的实现应：

* 接受第 5 至 15 章下良构的每个程序，并产生其中定义的可观察行为；
* 对每个非良构程序按 `lang`、`--lang` 或 `LARKIN_LANG` 所选语言发出带规范性码的诊断；
* 实现 `docs/ARCHITECTURE.md` 的字节码 ISA，包含 `MAKE_CLOSURE`（操作码 81，共 82 个操作码）；
* 提供 `build`、`run`、`check`、`fmt`、`test`、`task`、`config`、`lsp`、`lmm`、
  `debug`、`lko`、`nestle`、`decompile`、`dump-tokens`、`dump-ast` 与 `new` 子命令；
* 将编译器版本纳入增量缓存键，使版本提升使缓存单元失效一次。

实现可额外提供标准库模块、编辑器支持或优化，但不得改变良构程序的语义。
""")

sec(3, "4.2 Program conformance", """
A conforming program shall not rely on unspecified evaluation order, shall not
use a reserved keyword as an identifier (E1015), and shall not require implicit
numeric conversion (E3002). A strictly conforming program shall in addition use
only the constructs of clauses 5 to 15 and the normative modules of clause 18,
and shall not depend on the `native` target producing machine code.

A program that triggers a diagnostic is ill-formed for error-severity codes.
Warnings do not make a program ill-formed unless `warnings_as_errors` is set.
""", "4.2 程序符合性", """
符合本规范的程序不应依赖未规定的求值顺序，不应将保留字用作标识符（E1015），
不应要求隐式数值转换（E3002）。严格符合的程序还应只使用第 5 至 15 章的构造与
第 18 章的规范性模块，且不应依赖 `native` 目标产出机器码。

触发诊断的程序对错误级码而言是非良构的。警告不使程序非良构，除非设置了
`warnings_as_errors`。
""")

# ---------------------------------------------------------------- 5
sec(2, "5 Lexical elements", """
Source files shall be UTF-8 encoded. The lexer shall suppress `NEWLINE` tokens
inside `(` and `[` and shall preserve them inside `{`, so blocks depend on line
structure while call arguments and array literals may span lines.
""", "5 词法元素", """
源文件应为 UTF-8 编码。词法分析器应在 `(` 与 `[` 内抑制 `NEWLINE` 记号，并在
`{` 内保留，使块依赖行结构而调用参数与数组字面量可跨行。
""")

sec(3, "5.1 Keywords", """
The reserved keywords shall be: `fn`, `let`, `mut`, `if`, `else`, `while`, `for`,
`in`, `return`, `break`, `continue`, `loop`, `struct`, `enum`, `impl`, `trait`,
`match`, `import`, `export`, `as`, `from`, `true`, `false`, `nil`, `lazy`,
`try`, `except`, `finally`, `raise`, `with`, `class`, `newtype`, `type`,
`super`, `believe`, `and`, `or`, `not`, `do`, `until`, `guard`, `defer`, `is`,
`team`, `together`, `share`, `move`, `async`, `await`, `const`,
`static`, `switch`, `case`, `default`, `where`. Type keywords shall be
capitalised and case-sensitive: `Int`, `Float`, `Bool`, `Char`, `Str`, `Void`,
`Any`, `Long`, `Error`.

`repeat` shall be an ordinary identifier, not a keyword. `::<` shall not be a
token of its own: the lexer emits `::` followed by `<`.
""", "5.1 关键字", """
保留字应为：`fn`、`let`、`mut`、`if`、`else`、`while`、`for`、`in`、`return`、
`break`、`continue`、`loop`、`struct`、`enum`、`impl`、`trait`、`match`、`import`、
`export`、`as`、`from`、`true`、`false`、`nil`、`lazy`、`try`、`except`、`finally`、
`raise`、`with`、`class`、`newtype`、`type`、`super`、`believe`、`and`、`or`、
`not`、`do`、`until`、`guard`、`defer`、`is`、`team`、`together`、`share`、`move`、
`async`、`await`、`const`、`static`、`switch`、`case`、`default`、
`where`。类型关键字应大写且区分大小写：`Int`、`Float`、`Bool`、`Char`、
`Str`、`Void`、`Any`、`Long`、`Error`。

`repeat` 应为普通标识符而非关键字。`::<` 不应是独立记号：词法分析器依次产生
`::` 与 `<`。
""")

sec(3, "5.2 Literals", """
Implementations shall accept decimal, hexadecimal (`0x`) and binary (`0b`)
integers with `_` separators, `LONG` literals, floats with exponents, character
literals, escaped strings, raw strings (`r"..."`), multiline strings, `\\u{...}`
escapes, `true`, `false` and `nil`. `Int` arithmetic shall wrap at 64 bits;
`Int` division shall truncate toward zero and shall report R0003 on division by
zero.

```larkin
let a = 0xF + 0b10 + 1_000
let text = "escape: \\n end"
let raw = r"raw\\n"
```
""", "5.2 字面量", """
实现应接受带 `_` 分隔符的十进制、十六进制（`0x`）与二进制（`0b`）整数、
`LONG` 字面量、带指数的浮点数、字符字面量、转义字符串、原始字符串（`r"..."`）、
多行字符串、`\\u{...}` 转义、`true`、`false` 与 `nil`。`Int` 算术应在 64 位
回绕；`Int` 除法应向零截断，并在除以零时报告 R0003。

```larkin
let a = 0xF + 0b10 + 1_000
let text = "escape: \\n end"
let raw = r"raw\\n"
```
""")

sec(3, "5.3 Comments and whitespace", """
`#`, `//` and `/* */` comments shall be accepted; block comments shall nest.
`///` shall introduce a documentation comment. Whitespace shall be insignificant
except that a newline ends a statement (5.6). In the configuration DSL, `#`,
`//` and `/* */` shall also be comments.
""", "5.3 注释与空白", """
应接受 `#`、`//` 与 `/* */` 注释；块注释应可嵌套。`///` 引出文档注释。除换行
结束语句（5.6）外，空白不具语义。在配置 DSL 中，`#`、`//` 与 `/* */` 同样为注释。
""")

sec(3, "5.4 Operators and punctuation", """
Multi-character punctuation shall be recognised by maximal munch, longest
first: `...`, `**`, `==`, `!=`, `<=`, `>=`, `&&`, `||`, `->`, `=>`, `::`, `..`,
`+=`, `-=`, `*=`, `/=`, `%=`, `<<`, `>>`, followed by single-character
operators and delimiters. Two adjacent `*` prefix operators tokenize as one
`**` and shall be desugared into two nested unary `*` operators by the parser.
""", "5.4 运算符与标点", """
多字符标点应按最长匹配优先识别：`...`、`**`、`==`、`!=`、`<=`、`>=`、`&&`、
`||`、`->`、`=>`、`::`、`..`、`+=`、`-=`、`*=`、`/=`、`%=`、`<<`、`>>`，
随后是单字符运算符与分隔符。两个相邻前缀 `*` 记号化为一个 `**`，解析器应将其
脱糖为两层嵌套的一元 `*`。
""")

sec(3, "5.5 Attributes, macros and directives", """
An implementation shall support `@...` attributes (`@inline`, `@test`,
`@deprecated(...)`), declarative token macros introduced by
`#![macro name(params) { ... }]` and invoked as `name!(...)`, and compiler
directives of the form `#cfg(target: "...")`. File-level macro directives shall
appear before the declarations they control. Header definitions (`#let` in
`.lk` headers and companion `.lki` files) shall provide compile-time keys with
the reserved keys `test`, `entry`, `no_std` and `lang`.
""", "5.5 属性、宏与指令", """
实现应支持 `@...` 属性（`@inline`、`@test`、`@deprecated(...)`）、由
`#![macro name(params) { ... }]` 声明并以 `name!(...)` 调用的声明式记号宏，
以及 `#cfg(target: "...")` 形式的编译器指令。文件级宏指令应出现在其所控制的
声明之前。头定义（`.lk` 头中的 `#let` 与配套 `.lki` 文件）应提供编译期键，
保留键为 `test`、`entry`、`no_std` 与 `lang`。
""")

sec(3, "5.6 Optional semicolons", """
A newline shall terminate a statement; `;` shall be optional at end of line.
Two statements on one line shall be separated by `;` (E1009). The formatter
shall preserve every line break of the input and shall be idempotent.
""", "5.6 可选分号", """
换行应结束语句；行尾 `;` 应可选。同一行上的两条语句应以 `;` 分隔（E1009）。
格式化器应保留输入的每个换行，并应满足幂等性。
""")

# ---------------------------------------------------------------- 6
sec(2, "6 Types", """
The type system shall be static with optional annotations, and shall reject
implicit numeric conversions (E3002). Generic functions shall be
monomorphised; `impl` blocks and methods may declare their own type parameters.
""", "6 类型", """
类型系统应为静态并允许可选标注，且应拒绝隐式数值转换（E3002）。泛型函数应单态化；
`impl` 块与方法可声明各自的类型参数。
""")

sec(3, "6.1 Primitive and composite types", """
Primitive types shall be `Int`, `Float`, `Bool`, `Char`, `Str`, `Void`, `Any`,
`Long` and `Error`. Composite types shall include arrays `[T]`, tuples, function
types `fn(T) -> U`, structs, enums, classes, traits, optional types `T?` and
managed pointer types `&T`. Instances of `&T` shall be created by `&x` or
`&mut x` and dereferenced by `*p`.
""", "6.1 基本类型与复合类型", """
基本类型应为 `Int`、`Float`、`Bool`、`Char`、`Str`、`Void`、`Any`、`Long` 与
`Error`。复合类型应包含数组 `[T]`、元组、函数类型 `fn(T) -> U`、结构体、枚举、
类、trait、可选类型 `T?` 与托管指针类型 `&T`。`&T` 实例应由 `&x` 或 `&mut x`
创建，并以 `*p` 解引用。
""")

sec(3, "6.2 Type aliases and newtypes", """
`type Name = T` shall introduce an alias; `newtype Name = T` shall introduce a
distinct type whose single-value construction is a call with `call_kind`
`newtype`. An explicit cast shall be required to return to the base type.
""", "6.2 类型别名与 newtype", """
`type Name = T` 应引入别名；`newtype Name = T` 应引入独立类型，其单值构造为
`call_kind` 为 `newtype` 的调用。回到基类型应要求显式转换。
""")

sec(3, "6.3 Type subcategories", """
Type subcategories shall include `Int::Signed`, `Int::Unsigned`,
`Float::Finite`, `Float::Infinite`, `Str::Utf8`, `Str::Raw`, nested
subcategories and custom subcategories introduced by `impl Foo::Bar`. An
implicit upcast from a subcategory to its base type shall be permitted; a
downcast shall require `as` (E0711).
""", "6.3 类型子类别", """
类型子类别应包含 `Int::Signed`、`Int::Unsigned`、`Float::Finite`、
`Float::Infinite`、`Str::Utf8`、`Str::Raw`、嵌套子类别，以及由 `impl Foo::Bar`
引入的自定义子类别。应允许从子类别到其基类型的隐式上转；下转应要求 `as`（E0711）。
""")

sec(3, "6.4 Optionals and casts", """
`T?` shall denote a value that can be `nil`; postfix `!` shall unwrap it. `as`
shall perform an explicit cast and `as?` a safe cast. Runtime type tests shall
use `is`, `is not`, `not is`.
""", "6.4 可选类型与转换", """
`T?` 表示可为 `nil` 的值；后缀 `!` 应解包。`as` 应执行显式转换，`as?` 执行安全
转换。运行时类型测试应使用 `is`、`is not`、`not is`。
""")

sec(3, "6.5 Traits and implementations", """
Traits shall use static dispatch. `impl Trait for Type` shall provide a trait
implementation; `impl Type` shall provide inherent methods. Dynamic trait
objects are outside the scope of this edition (E3020); function type-parameter
bounds and `where` clauses are defined in clause 19.3 (E3030).
""", "6.5 trait 与实现", """
trait 应使用静态分派。`impl Trait for Type` 提供 trait 实现；`impl Type` 提供
固有方法。动态 trait 对象不在本版范围内（E3020）；函数类型参数约束与 `where`
子句由第 19.3 条规定（E3030）。
""")

sec(3, "6.6 Expression orientation", """
Blocks, `if`, `match` and loops shall be expressions: the last expression of a
function shall be its result when no `return` is present. A `match` shall be
exhaustive (E3012).
""", "6.6 表达式化", """
块、`if`、`match` 与循环应为表达式：无 `return` 时函数的最后一个表达式即其结果。
`match` 应穷尽（E3012）。
""")

# ---------------------------------------------------------------- 7
sec(2, "7 Expressions", "", "7 表达式", "")

sec(3, "7.1 Operator precedence", """
Full operator precedence shall be implemented. `**` shall be right-associative
and bind tighter than unary operators. Word operators `and`, `or`, `not` shall
be equivalent to their symbolic counterparts.
""", "7.1 运算符优先级", """
应实现完整运算符优先级。`**` 应右结合且比一元运算符结合更紧。`and`、`or`、`not`
等词运算符应与其符号对应物等价。
""")

sec(3, "7.2 Calls and turbofish values", """
Direct calls, method calls, value calls and enum-variant construction shall be
distinguished by the checker's `call_kind` annotation. `name::<T>` shall
explicitly instantiate a generic function as a first-class value; an
uninstantiated generic function value shall be E3027. `id::<Int>(x)` shall be
accepted as a call.
""", "7.2 调用与 turbofish 值", """
直接调用、方法调用、值调用与枚举变体构造应由检查器的 `call_kind` 标注区分。
`name::<T>` 应将泛型函数显式实例化为一等值；未实例化的泛型函数值应为 E3027。
`id::<Int>(x)` 应被接受为调用。
""")

sec(3, "7.3 Lambdas and closures", """
A lambda shall be spelled `fn(params) -> T { body }`. Free locals shall be
captured by value at closure creation in an ordered capture list; the checker
shall record a synthetic lifted name `module::__lambdaN` and codegen shall emit a
lifted function with captures as leading parameters plus `MAKE_CLOSURE`.
`return`, `break` and `continue` shall stay scoped to the lambda.
""", "7.3 lambda 与闭包", """
lambda 应写作 `fn(params) -> T { body }`。自由局部变量应在闭包创建时按值捕获，
形成有序捕获列表；检查器应记录合成的提升名 `module::__lambdaN`，代码生成应发出
以捕获为前置参数的提升函数并配合 `MAKE_CLOSURE`。`return`、`break` 与
`continue` 应保持限于 lambda 内部。
""")

sec(3, "7.4 Array, slice and tuple expressions", """
`[ ]` shall have three meanings — array literal, postfix indexing or
half-open slicing, and generic type arguments — disambiguated by the documented
speculative-parse algorithm in `brackets.md`. Slices shall be half-open
(`a[1..3]` keeps indices 1 and 2), while `match` range patterns shall be
inclusive. Tuple fields shall be accessible as `pair.0`, `pair.1`.
""", "7.4 数组、切片与元组表达式", """
`[ ]` 应具有三种含义——数组字面量、后缀索引或半开切片、泛型类型实参——并按
`brackets.md` 中规定的推测解析算法消歧。切片应为半开（`a[1..3]` 保留下标
1 与 2），而 `match` 区间模式应为闭区间。元组字段应可写作 `pair.0`、`pair.1`。
""")

sec(3, "7.5 Control-flow expressions", """
`if`/`else if`/`else`, `while`, `for ... in`, `loop`, `do ... while`,
`do ... until` and `match` shall be expressions. `break` and `continue` shall be
scoped to the nearest loop; `return` shall exit the enclosing function or
lambda.
""", "7.5 控制流表达式", """
`if`/`else if`/`else`、`while`、`for ... in`、`loop`、`do ... while`、
`do ... until` 与 `match` 应为表达式。`break` 与 `continue` 应限于最近的循环；
`return` 应退出所在函数或 lambda。
""")

sec(3, "7.6 `together` and `share`", """
`together { share a; share b }` shall evaluate its share expressions and yield a
tuple of their values. `share` shall only appear inside a `together` block.
""", "7.6 `together` 与 `share`", """
`together { share a; share b }` 应求值其各 share 表达式并产生由这些值组成的元组。
`share` 应仅出现在 `together` 块内。
""")

sec(3, "7.7 `async` and `await`", """
`async f(args)` shall admit a named function call as a task and evaluate
immediately to an `Int` task handle. The operand of `async` shall be a call to a
named function (E1002 otherwise). `await expr` shall wait for the task handle
and yield an opaque `Any` value; awaiting a value that is not an `Int` shall be
E3007.

The implementation shall be a task/future model, not stackful coroutines: the
synchronous stack VM cannot suspend and later resume a bytecode frame. While
waiting, the runtime shall continue to drive the scheduler so that other ready
tasks make progress.
""", "7.7 `async` 与 `await`", """
`async f(args)` 应将具名函数调用受理为任务，并立即求值为 `Int` 任务句柄。
`async` 的操作数应为对具名函数的调用（否则为 E1002）。`await expr` 应等待任务
句柄并产生不透明的 `Any` 值；等待非 `Int` 值应为 E3007。

实现应为任务/future 模型而非栈式协程：同步栈 VM 不能挂起并随后恢复字节码帧。
等待期间运行时应继续驱动调度器，使其他就绪任务保持推进。
""")

sec(3, "7.8 `believe` and compile-time rewrites", """
A `believe` block shall rewrite a compile-time expression. `cfg("key")` shall
be folded by codegen into a compile-time constant. These rewrites shall not
change the semantics of the remaining expressions.
""", "7.8 `believe` 与编译期重写", """
`believe` 块应重写编译期表达式。`cfg("key")` 应由代码生成折叠为编译期常量。
这些重写不应改变其余表达式的语义。
""")

# ---------------------------------------------------------------- 8
sec(2, "8 Statements and control flow", "", "8 语句与控制流", "")

sec(3, "8.1 Bindings and assignment", """
`let` shall introduce an immutable binding, `let mut` a mutable one. Assignment
operators shall include `=`, `+=`, `-=`, `*=`, `/=`, `%=`. Destructuring
`let`/`for` bindings shall be supported for tuples and structs; `_` shall be a
wildcard in patterns, not a usable binding.
""", "8.1 绑定与赋值", """
`let` 应引入不可变绑定，`let mut` 引入可变绑定。赋值运算符应包含 `=`、`+=`、
`-=`、`*=`、`/=`、`%=`。元组与结构体的解构 `let`/`for` 绑定应被支持；`_` 在
模式中为通配符，不是可用绑定。
""")

sec(3, "8.2 `guard`, `defer` and early exits", """
`guard cond else { ... }` shall be a statement whose `else` block shall exit
the scope. `defer` shall register LIFO cleanup that runs on every exit of its
block, including `return`, `break` and `continue`. `finally` shall run on
`return`, `break` and `continue` as well as normal completion.
""", "8.2 `guard`、`defer` 与提前退出", """
`guard cond else { ... }` 应为语句，其 `else` 块应退出所在作用域。`defer` 应登记
LIFO 清理，在其块的每次退出时运行，包含 `return`、`break` 与 `continue`。
`finally` 应在 `return`、`break`、`continue` 及正常完成时均运行。
""")

sec(3, "8.3 Loops", """
`while`, `for ... in`, `loop`, `do ... while` and `do ... until` shall be
supported. `break` and `continue` shall be usable in every loop form. A loop
used as an expression shall yield the value produced by its body or `break`.
""", "8.3 循环", """
应支持 `while`、`for ... in`、`loop`、`do ... while` 与 `do ... until`。
`break` 与 `continue` 应可用于每种循环形式。循环用作表达式时应产生其体或
`break` 给出的值。
""")

sec(3, "8.4 Statement termination", """
See 5.6. A newline inside `{` shall be a real `NEWLINE` token; the parser shall
treat it as a statement terminator.
""", "8.4 语句终止", """
见 5.6。`{` 内的换行应为真实 `NEWLINE` 记号，解析器应将其作为语句终止符处理。
""")

sec(3, "8.5 Attributes on declarations", """
`@test` shall mark a function for `larkin test`; `@inline` and `@deprecated(...)`
shall be recognised by the checker. Unknown attributes shall be diagnosed.
""", "8.5 声明上的属性", """
`@test` 应将函数标记为供 `larkin test` 使用；检查器应识别 `@inline` 与
`@deprecated(...)`。未知属性应被诊断。
""")

# ---------------------------------------------------------------- 9
sec(2, "9 Declarations and module structure", "", "9 声明与模块结构", "")

sec(3, "9.1 Functions and methods", """
`fn name(params) -> T { ... }` shall declare a function. Method declarations
may use `self` and `super`. A class method whose body does not reference `self`
or `super` and which is not `init` shall be static and callable as
`Class::fn(args)`; calling an instance method through the class shall be E2021.
""", "9.1 函数与方法", """
`fn name(params) -> T { ... }` 应声明函数。方法声明可使用 `self` 与 `super`。
类方法体不引用 `self` 或 `super` 且不是 `init` 时，应为静态方法并可按
`Class::fn(args)` 调用；通过类调用实例方法应为 E2021。
""")

sec(3, "9.2 Structs, enums, classes and teams", """
`struct`, `enum`, `class` and `team` declarations shall be supported. Class
inheritance shall use `class Derived(Base)`. Enum variants may carry payloads.
A `team` shall group functions whose sibling calls resolve before module
functions.
""", "9.2 结构体、枚举、类与 team", """
应支持 `struct`、`enum`、`class` 与 `team` 声明。类继承应使用
`class Derived(Base)`。枚举变体可携带载荷。`team` 应将其成员函数的同级调用
解析优先于模块函数。
""")

sec(3, "9.3 Imports and exports", """
Five import forms shall be supported, with `::` and `.` path equivalence.
`export` shall mark a declaration as part of a module's interface. Directory
modules shall be `mod.lk` files. Import cycles shall be reported with the full
chain (E0501); missing modules shall be E0502; removed exports shall be E0503.
""", "9.3 导入与导出", """
应支持五种导入形式，且 `::` 与 `.` 路径等价。`export` 应将声明标记为模块接口的
一部分。目录模块应为 `mod.lk` 文件。导入环应带完整链条报告（E0501）；模块缺失
应为 E0502；导出被移除应为 E0503。
""")

sec(3, "9.4 Module-level bindings and `lazy`", """
Module-level `let` and `mut` globals shall be shared between threads. `lazy fn`,
`lazy let`, `lazy mut` and `lazy import` shall use a VM one-shot state machine
with thread-safe first-access semantics; cycles shall be E0801.
""", "9.4 模块级绑定与 `lazy`", """
模块级 `let` 与 `mut` 全局量应在线程间共享。`lazy fn`、`lazy let`、`lazy mut`
与 `lazy import` 应使用 VM 一次性状态机，具备线程安全的首次访问语义；环应为
E0801。
""")

sec(3, "9.5 Scripts and entry points", """
A `.lks` script shall execute top-down inside a synthetic `__script` function
and shall not require `fn main` or a project file. A project entry shall be
`src/main.lk` by default; `fn main(argv: [Str])` shall receive program
arguments.
""", "9.5 脚本与入口", """
`.lks` 脚本应在合成的 `__script` 函数内自顶向下执行，且不要求 `fn main` 或项目
文件。项目入口默认应为 `src/main.lk`；`fn main(argv: [Str])` 应接收程序参数。
""")

sec(3, "9.6 Header definitions", """
`#let` keys and companion `.lki` files shall be merged into the project model.
Reserved keys shall be `test`, `entry`, `no_std`, `lang`; custom keys shall be
queryable by `cfg("config::key")`. Violations shall use E07xx/W07xx codes.
""", "9.6 头定义", """
`#let` 键与配套 `.lki` 文件应合并进项目模型。保留键应为 `test`、`entry`、
`no_std`、`lang`；自定义键应可由 `cfg("config::key")` 查询。违规应使用
E07xx/W07xx 码。
""")

# ---------------------------------------------------------------- 10-13
sec(2, "10 Patterns and matching", """
Patterns shall include literals, inclusive ranges, bindings, guards,
wildcards, tuples, enum variants and `nil`. Exhaustiveness shall be checked
(E3012). A guard (`if expr`) shall be checked after the pattern binds and shall
be of type `Bool`. Match arms shall be evaluated in source order; the first
matching arm shall determine the value.
""", "10 模式与匹配", """
模式应包含字面量、闭区间、绑定、卫式、通配符、元组、枚举变体与 `nil`。
应检查穷尽性（E3012）。卫式（`if expr`）应在模式绑定之后检查且应为 `Bool` 类型。
匹配臂应按源码顺序求值，首个匹配的臂决定结果值。
""")

sec(2, "11 Generics and monomorphisation", """
Generic functions, structs, enums, traits and `impl` blocks shall be
monomorphised. Generic functions shall be compiled once as templates named
`module::fn`; the linker shall clone a template for every concrete
instantiation `module::fn$Int` requested by any unit. `fn` constants shall count
as call sites for template instantiation. Explicit (`identity[Int](7)`) and
inferred (`identity(8)`) type arguments shall both be supported. A generic
function calling another generic function shall dispatch to the callee's
template when the type argument is itself a type parameter.
""", "11 泛型与单态化", """
泛型函数、结构体、枚举、trait 与 `impl` 块应单态化。泛型函数应只编译一次为
名为 `module::fn` 的模板；链接器应为任一单元请求的每个具体实例
`module::fn$Int` 克隆模板。`fn` 常量应计入模板实例化的调用点。显式
（`identity[Int](7)`）与推导（`identity(8)`）类型实参均应支持。泛型函数调用另一
泛型函数时，若类型实参本身是类型形参，应分派到被调方的模板。
""")

sec(2, "12 Errors, exceptions and cleanup", """
`try`/`except`/`finally`/`raise` shall be supported. `CustomError(E|W|R, code,
message)` shall construct an error value; an uncaught `W` error shall print a
warning and continue, an `E` error shall be catchable, and an `R` error shall
be a runtime failure. `with expr as name { ... }` shall desugar to
`try`/`finally` so that `exit` also runs while unwinding; `enter` shall provide
the bound value. Error-kind literals shall use `E`, `W`, `R`.
""", "12 错误、异常与清理", """
应支持 `try`/`except`/`finally`/`raise`。`CustomError(E|W|R, code, message)`
应构造错误值；未捕获的 `W` 错误应打印警告并继续，`E` 错误应可捕获，`R` 错误
应为运行时失败。`with expr as name { ... }` 应脱糖为 `try`/`finally`，使 `exit`
在异常展开时同样运行；`enter` 应提供绑定值。错误种类字面量应使用 `E`、`W`、`R`。
""")

sec(2, "13 Memory model and ownership", """
Memory shall be VM-managed. Managed memory blocks shall be allocated with
`mem_alloc`, read with `mem_read`, written with `mem_write`, measured with
`mem_len` and freed with `mem_free`; use after free shall be R0011. Raw
pointers and manual memory management shall be outside scope.

`&x` shall be a shared borrow and `&mut x` a mutable borrow; both shall produce
`&T` managed-pointer values with unchanged VM semantics. A mutable borrow shall
be exclusive. Active borrows shall be released by the checker at the closing
brace of their block, so lifetimes are inferred from checker scopes without
annotation syntax. Conflicts shall be E4001 (second `&mut`), E4002 (`&` of a
mutably borrowed value), E4003 (use of the original name while borrowed), E4004
(a borrow escaping the owning function) and E4005 (`&mut` of an immutable
binding).

`move x` shall transfer ownership of a binding; reads, writes, borrows and
second moves of the original name shall be E4006 until a new `let` rebinds it.
Move/borrow state shall be isolated per function and per lambda body; lambda
captures shall count as uses of the outer binding. `move` shall compile to its
operand, so VM value semantics are unchanged.
""", "13 内存模型与所有权", """
内存应由 VM 托管。托管内存块应以 `mem_alloc` 分配、以 `mem_read` 读取、以
`mem_write` 写入、以 `mem_len` 测量、以 `mem_free` 释放；释放后使用应为 R0011。
裸指针与手动内存管理不在范围内。

`&x` 应为共享借用，`&mut x` 为可变借用；二者均应产生 `&T` 托管指针值且 VM 语义
不变。可变借用应排他。有效借用应由检查器在其块的右花括号处释放，因而生存期由
检查器作用域推导，无需标注语法。冲突应为 E4001（第二次 `&mut`）、E4002
（对已被可变借用值取 `&`）、E4003（借用期间使用原名）、E4004（借用逃出所属函数）
与 E4005（对不可变绑定取 `&mut`）。

`move x` 应转移绑定所有权；在新的 `let` 重绑定之前，对原名的读、写、借用与
二次 move 均应为 E4006。move/借用状态应按函数与 lambda 体隔离；lambda 捕获应
计为对外层绑定的使用。`move` 应编译为其操作数，故 VM 值语义不变。
""")

# ---------------------------------------------------------------- 14
sec(2, "14 Concurrency model", """
The VM shall be a synchronous recursive stack machine. Execution state (call
stacks and locals) shall be per thread; globals and lazy cells shall be shared
under locks. Worker threads shall be daemon threads; `join` shall be used to
surface failures as R0017.
""", "14 并发模型", """
VM 应为同步递归栈机。执行状态（调用栈与局部变量）应按线程隔离；全局量与 lazy
单元应在锁下共享。工作线程应为守护线程；应使用 `join` 将失败以 R0017 呈现。
""")

sec(3, "14.1 Threads and synchronisation", """
An implementation shall provide `spawn(function, args)`, `Thread.join`,
`join_timeout`, `is_alive`, `detach` and `result`, plus `count`, `current_id`,
`sleep`, `yield`, thread-local `tls_set`/`tls_get`, mutexes (`lock`, `try_lock`,
`unlock`, `with_lock`), bounded or unbounded channels (`send`, `recv`,
`try_recv`, `close`, `size`) and atomic integers (`load`, `store`, `add`).
`recv` and `try_recv` shall return `nil` when the channel is closed or no
message arrived. `with_lock` shall release the lock even when the body raises.
""", "14.1 线程与同步", """
实现应提供 `spawn(function, args)`、`Thread.join`、`join_timeout`、`is_alive`、
`detach` 与 `result`，以及 `count`、`current_id`、`sleep`、`yield`、线程私有的
`tls_set`/`tls_get`、互斥锁（`lock`、`try_lock`、`unlock`、`with_lock`）、
有界或无界通道（`send`、`recv`、`try_recv`、`close`、`size`）与原子整数
（`load`、`store`、`add`）。通道关闭或无消息到达时，`recv` 与 `try_recv` 应返回
`nil`。体抛出异常时 `with_lock` 仍应释放锁。
""")

sec(3, "14.2 Task-based asynchronous execution", """
See 7.7. The runtime shall admit each task as a task control block with a
priority and a time quantum, and the scheduler's grant shall authorise the
worker to start. `await` and `run` shall tick the scheduler. The `std::future`
module shall provide `wait`, `poll`, `run`, `sleep`, `all`, `race`, `cancel`,
`count`, `pending` and `stats`.
""", "14.2 基于任务的异步执行", """
见 7.7。运行时应将每个任务受理为带优先级与时间片的任务控制块，并由调度器的
grant 授权工作线程启动。`await` 与 `run` 应拨动调度器。`std::future` 模块应提供
`wait`、`poll`、`run`、`sleep`、`all`、`race`、`cancel`、`count`、`pending` 与
`stats`。
""")

sec(3, "14.3 Deterministic scheduler", """
The `std::sched` module shall be pure state: no OS threads, no clocks and no
I/O. A scheduler shall own tasks identified by integer pids, each with a static
priority, a time quantum in ticks and a state in `READY = 0`, `RUNNING = 1`,
`BLOCKED = 2`, `DONE = 3`. `tick` shall consume one tick of the running task;
on quantum expiry the task shall return to `READY` and the highest-priority
`READY` task shall be selected, with round-robin within a priority group.
`grant` shall mark the selected task `RUNNING` and return its pid (or `-1` when
idle). All operations shall be guarded so that a FakeOS kernel and Larkin worker
threads may tick the same scheduler concurrently.
""", "14.3 确定性调度器", """
`std::sched` 模块应为纯状态：无操作系统线程、无时钟、无 I/O。调度器应拥有由整数
pid 标识的任务，每个任务具有静态优先级、以拍计的时间片以及
`READY = 0`、`RUNNING = 1`、`BLOCKED = 2`、`DONE = 3` 之一的状态。`tick` 应消耗
运行任务的一拍；时间片耗尽时任务应回到 `READY`，并选择最高优先级的 `READY`
任务，同一优先级组内按轮转。`grant` 应将所选任务标记为 `RUNNING` 并返回其 pid
（空闲时为 `-1`）。所有操作应加锁，使 FakeOS 内核与 Larkin 工作线程可并发拨动
同一调度器。
""")

sec(3, "14.4 Task isolation from explicitly created schedulers", """
The scheduler used by `std::future` shall be a reserved default scheduler
handle; `std::sched::create` shall return an independent handle. A conforming
implementation shall ensure that the two do not share a run queue, so that a
FakeOS kernel driven by explicit ticks cannot starve asynchronous tasks.
""", "14.4 与显式调度器的任务隔离", """
`std::future` 使用的调度器应为保留的默认调度器句柄；`std::sched::create` 应返回
独立句柄。符合本规范的实现应保证二者不共享运行队列，使由显式拨拍驱动的 FakeOS
内核不会使异步任务饥饿。
""")

# ---------------------------------------------------------------- 15-18
sec(2, "15 Configuration DSL", """
A project may use `project.yml` or the Larkin configuration DSL. The same
declarative language shall be used by `*.lkc`, `*.lkconfig` and `.config.lks`.
Project discovery shall search `project.yml` first, then `.config.lks`, then
`*.lkc`/`*.lkconfig` in name order.

The DSL shall accept `key = value` or `key: value`, `section { ... }`,
`task <name> = "command"`, `task <name> { ... }`, `task { ... }` and an
optional `config { ... }` wrapper. Values shall be quoted strings, integers,
floats, `true`/`false`/`nil` and arrays; `;` and `,` separators shall be
optional. The parser shall accept literals only: a configuration file shall
never execute Larkin code or shell commands; commands shall run only through
`larkin task`.

The result shall be a dictionary in the shape of `project.yml`, so the existing
configuration validator supplies defaults, type checks and E060x/W0601
diagnostics. DSL syntax errors shall use E0603. `larkin config` shall provide
`--check`, `--json` and `--emit`.
""", "15 配置 DSL", """
项目可使用 `project.yml` 或 Larkin 配置 DSL。`*.lkc`、`*.lkconfig` 与
`.config.lks` 应共用同一套声明式语言。项目发现应先查 `project.yml`，再查
`.config.lks`，最后按名称顺序查 `*.lkc`/`*.lkconfig`。

DSL 应接受 `key = value` 或 `key: value`、`section { ... }`、
`task <name> = "command"`、`task <name> { ... }`、`task { ... }` 以及可选的
`config { ... }` 包裹。值应为带引号字符串、整数、浮点、`true`/`false`/`nil`
与数组；`;` 与 `,` 分隔符应可选。解析器应只接受字面量：配置文件不应执行
Larkin 代码或 shell 命令；命令应仅通过 `larkin task` 运行。

结果应为 `project.yml` 形状的字典，由既有配置校验器提供默认值、类型检查与
E060x/W0601 诊断。DSL 语法错误应使用 E0603。`larkin config` 应提供 `--check`、
`--json` 与 `--emit`。
""")

sec(2, "16 Diagnostics and incremental compilation", """
Diagnostics shall carry a code, source excerpt with a coloured caret, an
explanation, an actionable help text, jump hints to related locations and, for
runtime errors, a call stack. `NO_COLOR`, `--color` and `--lang` shall be
honoured. The message catalogue shall contain 155 codes; DSL syntax errors and
configuration errors shall reuse existing codes rather than add new ones.

Incremental compilation shall key each unit by module, compiler version,
optimisation level, debug info, target, target triple, source hash and the
interface hashes of direct dependencies. The cache shall use an inter-process
lock with stale-lock recovery, tolerate corruption and report hits/misses with
`--verbose`. The formatter and the `project.yml` task block shall be
configuration-only and shall not touch the compiler or the cache.
""", "16 诊断与增量编译", """
诊断应携带码、带彩色插入符的源码片段、解释、可操作的帮助文本、指向相关位置的
跳转提示，运行时错误还应带调用栈。应遵循 `NO_COLOR`、`--color` 与 `--lang`。
消息目录应包含 155 个码；DSL 语法错误与配置错误应复用既有码而非新增码。

增量编译应以模块、编译器版本、优化级别、调试信息、目标、目标三元组、源码哈希
与直接依赖的接口哈希作为每个单元的键。缓存应使用带陈旧锁恢复的进程间锁，容忍
损坏，并以 `--verbose` 报告命中/未命中。格式化器与 `project.yml` 的 `task` 块
应仅为配置，不应触及编译器或缓存。
""")

sec(2, "17 VirtualASM interface", """
VirtualASM shall be an embedded virtual assembly language with 39 instruction
mnemonics including `HLT` and `CALL_LK`, 16 registers `r0`..`r15`, a
65536-word memory, labels, interrupts with a vector table at `0x100`–`0x1FF`,
privileged mode and `VASM2xx` diagnostics. Mnemonics and registers shall be
case-insensitive; labels shall be case-sensitive.

`CALL_LK` shall call a registered Larkin symbol synchronously with no
arguments; only an exact Python `int` return value shall be written to `r0`.
`vas::export` shall publish a Larkin function under a symbol name. A FakeOS
kernel may use `std::sched` as its tick-driven scheduler (14.3); `CALL_LK`
callbacks shall never be handed the Larkin parser.
""", "17 VirtualASM 接口", """
VirtualASM 应为内嵌虚拟汇编语言，具备含 `HLT` 与 `CALL_LK` 在内的 39 条指令
助记符、16 个寄存器 `r0`..`r15`、65536 字内存、标号、位于 `0x100`–`0x1FF` 的
中断向量表、特权模式与 `VASM2xx` 诊断。助记符与寄存器应不区分大小写；标号应
区分大小写。

`CALL_LK` 应无参同步调用已注册的 Larkin 符号；仅精确的 Python `int` 返回值应
写入 `r0`。`vas::export` 应以符号名发布 Larkin 函数。FakeOS 内核可将 `std::sched`
用作按拍驱动的调度器（14.3）；`CALL_LK` 回调不应交给 Larkin 解析器。
""")

sec(2, "18 Standard library (normative module set)", """
A conforming implementation shall provide the following modules: `std::io`,
`std::os`, `std::sys`, `std::json`, `std::yml`, `std::base64`, `std::ast`,
`std::network`, `std::crawler`, `std::py`, `std::time`, `std::random`,
`std::path`, `std::hash`, `std::isyu`, `std::thread`, `std::future` and
`std::sched`.

`std::network` shall provide an HTTP client (all common verbs, timeout wrappers,
binary responses, URL escaping and query helpers, DNS resolution) plus raw TCP
clients/servers, peer/local addresses, non-blocking polls and UDP datagrams.
`std::yml` shall provide YAML subset values. `std::sys::version()` shall return
the edition string `0.2.5`.

The `examples/network-all` project shall be a normative conformance test: it
shall start its own loopback servers and exercise every public network API
against them without external network access. `examples/syntax-all` shall be a
normative syntax conformance test covering the constructs of clauses 5 to 15.
""", "18 标准库（规范性模块集合）", """
符合本规范的实现应提供下列模块：`std::io`、`std::os`、`std::sys`、`std::json`、
`std::yml`、`std::base64`、`std::ast`、`std::network`、`std::crawler`、`std::py`、
`std::time`、`std::random`、`std::path`、`std::hash`、`std::isyu`、`std::thread`、
`std::future` 与 `std::sched`。

`std::network` 应提供 HTTP 客户端（各种常用动词、超时包装、二进制响应、URL 转义
与查询辅助、DNS 解析）以及原始 TCP 客户端/服务器、对端/本地地址、非阻塞轮询与
UDP 数据报。`std::yml` 应提供 YAML 子集值。`std::sys::version()` 应返回本版
字符串 `0.2.5`。

`examples/network-all` 项目应为规范性一致性测试：应自行启动回环服务器，并在不
访问外部网络的条件下对其测试每个公开网络 API。`examples/syntax-all` 应为覆盖
第 5 至 15 章构造的规范性语法一致性测试。
""")

# ---------------------------------------------------------------- annexes
sec(2, "19 Pre-release language extensions (0.2.5-PreRelease1)", """
19.1 **String interpolation.** A `$"..."` string may contain `{expr}`
interpolations; each expression shall be converted with `str` and concatenated
with the literal parts. Literal braces may be nested; an unmatched `{` is a
syntax error (`E1007`).

19.2 **Default arguments.** A parameter may carry `= expr`. When a call omits
trailing arguments, the checker shall append copies of the default expressions
before arity and type checking. Defaults shall be compile-time constant
expressions (literals and unary operators on literals); a non-constant default
shall be `E3031`. The constant value shall be stored in the module interface so
an importing module can supply the omitted argument. Parameters without
defaults shall precede those with defaults.

19.3 **Trait bounds.** A function's type-parameter list may declare
`[T: Show + Eq]` and a `where` clause may add further bounds before the body.
On instantiation the checker shall substitute the actual type arguments and
verify an `impl Trait for Type` block exists for each bound; a missing
implementation shall be `E3030`. Monomorphisation and the `FnSig` interface are
unchanged. Bounds on associated types are parsed and exported but not checked.

19.4 **Storage durations.** `const NAME: T = literal` is a compile-time
constant; a non-constant initializer shall be `E3031` (the same code applies
to default argument values). `static NAME: T = expr`
and `static mut NAME: T = expr` have static storage duration; assigning through
the plain name of a `static mut` shall be `E3032` and requires a `&mut` borrow
and a pointer write instead.

19.5 **`switch` expressions.** `switch subject { case v: body ... default: body }`
shall desugar to `match` arms (one arm per `case` value, `default` to a
wildcard arm). Exhaustiveness, typing and code generation are those of `match`.

19.6 **Typed empty arrays.** `[T]()` shall construct an empty array whose
element type is `T`, reusing the generic type-argument syntax; `let xs = []`
without context remains `E3023`. Delayed inference from a later `push` shall
not be performed.

19.7 **Reserved words.** `const`, `static`, `switch`, `case`, `default` and
`where` are reserved keywords (clause 5.1) and shall be reflected in the
editor syntax, completion and hover assets.
""", "19 预发布语言扩展（0.2.5-PreRelease1）", """
19.1 **字符串插值。** `$"..."` 字符串可包含 `{expr}` 插值；每个表达式应通过
`str` 转换并与字面量片段拼接。字面量花括号可嵌套，未匹配的 `{` 是语法错误
（`E1007`）。

19.2 **默认参数。** 形参可带 `= expr`。调用省略尾部实参时，检查器应在元数与
类型检查前补入默认表达式的副本。默认值应为字面量或常量表达式；无默认值的形参
应排在有默认值的形参之前。

19.3 **特质约束。** 函数的类型参数表可声明 `[T: Show + Eq]`，函数体前可有
`where` 子句追加约束。实例化时检查器应代入实际类型实参，并逐条确认存在
`impl Trait for Type` 块；缺少实现应为 `E3030`。单态化与 `FnSig` 接口不变。
关联类型上的约束可被解析并导出，但不做检查。

19.4 **存储期。** `const NAME: T = literal` 是编译期常量；非常量初值应为
`E3031`（默认参数值复用同一码）。`static NAME: T = expr` 与
`static mut NAME: T = expr` 具有静态存储期；
直接用名字给 `static mut` 赋值应为 `E3032`，需改用 `&mut` 借用与指针写入。

19.5 **`switch` 表达式。** `switch subject { case v: body ... default: body }`
应脱糖为 `match` 分支（每个 `case` 值一条，`default` 为通配分支）。穷尽性、
类型检查与代码生成沿用 `match`。

19.6 **带类型空数组。** `[T]()` 应构造元素类型为 `T` 的空数组，复用泛型类型实参
语法；无上下文的 `let xs = []` 仍为 `E3023`。不应从后续 `push` 做延迟推断。

19.7 **保留字。** `const`、`static`、`switch`、`case`、`default` 与 `where` 是
保留关键字（第 5.1 条），并应在编辑器语法、补全与 hover 资产中体现。
""")

sec(2, "20 Contracts and instant programming (0.2.5-PreRelease2)", """
20.1 **Declarative contracts.** A function signature may carry `pre { cond }`
and `post { cond }` clauses before its body. Preconditions shall be checked on
entry; postconditions shall be checked on normal exit and on every `return`,
with `result` denoting the returned value. A `contract_assert cond` statement
shall check an invariant inside a body. Conditions shall be `Bool`
expressions; a clause containing a declaration shall be `E3034`.

20.2 **Contract levels.** The level shall be `ignore`, `observe` or `enforce`
(default `enforce`), selected by `--contract-level` or
`LARKIN_CONTRACT_LEVEL`. `ignore` shall emit no assertion bytecode;
`observe` shall record violations without terminating execution; `enforce`
shall raise `R0018` on a false condition. The level shall be part of the
incremental cache key (clause 16).

20.3 **Prefix increment and decrement.** `++e` / `--e` shall desugar to
`e = e + 1` / `e = e - 1`; `e` shall be an assignable place (local, index or
field), otherwise `E3033`. The postfix form shall not be provided. Assignment
to an immutable binding remains `E2005`.

20.4 **Conditional expansion.** In statement position `[cond] stmt` and
`[cond] { ... }` shall desugar to an `if` expression without an `else`
branch; `cond` shall use the condition grammar of clause 7. This is the fifth
meaning of `[ ]` in the speculative disambiguation of clause 5.4.

20.5 **Implicit `for` bindings.** `for name in iterable` shall bind `name` as
an immutable block-scoped binding whose type is the element type of the
iterable; `for mut name in ...` shall bind it mutably. `while` shall not
declare bindings. No language-level built-in mutable global `i` shall exist.
`_` shall be a repeatable ignore placeholder in destructuring, parameters and
loops.

20.6 **Instant-programming environment.** `larkin repl` shall compile and
execute submissions through the normal pipeline on a persistent virtual
machine, keep declarations visible, echo trailing expressions, continue
incomplete input and recover from a failing line without ending the session.

20.7 **Context keywords and non-goals.** `contract_assert` is a reserved
keyword (clause 5.1); `pre` and `post` are context keywords recognised on a
function signature only, so that ordinary identifiers such as
`export fn post(...)` remain valid. All three shall appear in the editor
assets.
Static reflection, `std::simd`, sender/receiver concurrency, profiles,
`dyn Trait`, C-style three-clause `for`, `unsafe` and a native/LLVM backend
are outside the scope of this edition; route A remains in force for 0.2.5
(see Annex C for the declared post-0.2.5 route change).
""", "20 契约与即时编程（0.2.5-PreRelease2）", """
20.1 **声明式契约。** 函数签名可在函数体前带 `pre { 条件 }` 与 `post { 条件 }`
子句。前置条件应在入口检查；后置条件应在正常结束及每个 `return` 处检查，
`result` 表示返回值。`contract_assert 条件` 语句用于检查函数体内部不变量。
条件应为 `Bool` 表达式；子句中含声明应为 `E3034`。

20.2 **契约级别。** 级别应为 `ignore`、`observe` 或 `enforce`（默认
`enforce`），由 `--contract-level` 或 `LARKIN_CONTRACT_LEVEL` 选择。`ignore`
不应生成断言字节码；`observe` 应记录违规而不终止执行；`enforce` 在条件为假时
应抛出 `R0018`。该级别应参与增量缓存键（第 16 章）。

20.3 **前缀自增自减。** `++e` / `--e` 应脱糖为 `e = e + 1` / `e = e - 1`；
`e` 应为可赋值的位（局部绑定、索引或字段），否则为 `E3033`。不提供后缀形式。
对不可变绑定赋值仍为 `E2005`。

20.4 **条件展开。** 语句位置的 `[条件] 语句` 与 `[条件] { ... }` 应脱糖为无
`else` 分支的 `if` 表达式；条件使用第 7 章的条件文法。这是第 5.4 条 `[ ]`
推测消歧的第五种含义。

20.5 **`for` 隐式绑定。** `for name in 可迭代对象` 应把 `name` 绑定为块级
不可变绑定，类型取自可迭代对象的元素类型；`for mut name in ...` 绑定为可变。
`while` 不声明绑定。不应存在语言内置的可变全局 `i`。`_` 是可在解构、参数与
循环中重复使用的忽略占位符。

20.6 **即时编程环境。** `larkin repl` 应通过正常编译流程在常驻虚拟机上编译并
执行每次提交，保持声明可见、回显末尾表达式、续接不完整输入，并在单行出错后
恢复而不终止会话。

20.7 **上下文关键字与非目标。** `contract_assert` 是保留关键字
（第 5.1 条）；`pre` 与 `post` 是仅在函数签名上识别的上下文关键字，因此
`export fn post(...)` 这类普通标识符仍然合法。三者都应出现在编辑器资产中。静态反射、`std::simd`、
sender/receiver 并发、profiles、`dyn Trait`、C 风格三段式 `for`、`unsafe`
与原生/LLVM 后端均不在本版范围内；路线 A 在 0.2.5 内仍然有效
（0.2.5 之后的路线转向见附录 C）。
""")

sec(2, "Annex A (normative) Grammar summary", """
```text
file        := item*
item        := decl | import | export
decl        := fn | let | mut | struct | enum | impl | trait | class
             | team | type | newtype | lazy | "macro" | "cfg"
expr        := literal | IDENT | unary | binary | call | lambda
             | asyncExpr | awaitExpr | moveExpr | togetherExpr
             | ifExpr | matchExpr | loopExpr | block | array | tuple | slice
asyncExpr   := "async" call
awaitExpr   := "await" expr
moveExpr    := "move" expr
togetherExpr:= "together" "{" share* "}"
configFile  := configItem*
configItem  := "config" "{" configItem* "}"
             | IDENT ( "=" | ":" ) configValue
             | IDENT "{" configItem* "}"
             | "task" IDENT ( ( "=" | ":" ) configValue | "{" configItem* "}" )
             | "task" "{" configItem* "}"
configValue := STRING | NUMBER | "true" | "false" | "nil"
             | "[" [ configValue ( "," configValue )* ] "]"
             | "{" [ IDENT ( "=" | ":" ) configValue ( "," ... )* ] "}"
```

The grammar above is a summary. The parser's speculative disambiguation for
`[ ]`, `::<`, `**` and optional semicolons is normative as described in 5.4,
5.6, 7.2 and 7.4.
""", "附录 A（规范性）语法摘要", """
```text
file        := item*
item        := decl | import | export
decl        := fn | let | mut | struct | enum | impl | trait | class
             | team | type | newtype | lazy | "macro" | "cfg"
expr        := literal | IDENT | unary | binary | call | lambda
             | asyncExpr | awaitExpr | moveExpr | togetherExpr
             | ifExpr | matchExpr | loopExpr | block | array | tuple | slice
asyncExpr   := "async" call
awaitExpr   := "await" expr
moveExpr    := "move" expr
togetherExpr:= "together" "{" share* "}"
configFile  := configItem*
configItem  := "config" "{" configItem* "}"
             | IDENT ( "=" | ":" ) configValue
             | IDENT "{" configItem* "}"
             | "task" IDENT ( ( "=" | ":" ) configValue | "{" configItem* "}" )
             | "task" "{" configItem* "}"
configValue := STRING | NUMBER | "true" | "false" | "nil"
             | "[" [ configValue ( "," configValue )* ] "]"
             | "{" [ IDENT ( "=" | ":" ) configValue ( "," ... )* ] "}"
```

上述语法为摘要。解析器对 `[ ]`、`::<`、`**` 与可选分号的推测消歧按 5.4、5.6、
7.2 与 7.4 所述为规范性内容。
""")

sec(2, "Annex B (normative) Diagnostic code ranges", """
```text
E01xx  lexer and parser errors       E02xx  control-flow and error-kind errors
E03xx  type and call errors          E05xx  import and module errors
E06xx  project configuration errors  E07xx  header definition errors
E08xx  lazy initialisation errors    E10xx  syntax errors (E1015 keywords)
E20xx  v0.2.3 / v0.2.4 additions    E30xx  type-system and generics
E40xx  borrow checker and ownership  W0xxx  warnings
R00xx  runtime errors                VASM2xx  VirtualASM machine errors
```

The catalogue shall contain exactly 155 codes. New syntax shall reuse existing
ranges (`E1002` for a malformed `async`, `E3007` for awaiting a non-`Int`,
`E0603` for DSL syntax, `R0017` for concurrency failures); this edition adds
exactly three codes: `E3033`, `E3034` and `R0018` (clause 20).
""", "附录 B（规范性）诊断码区间", """
```text
E01xx  词法与解析错误               E02xx  控制流与错误种类错误
E03xx  类型与调用错误               E05xx  导入与模块错误
E06xx  项目配置错误                 E07xx  头定义错误
E08xx  lazy 初始化错误              E10xx  语法错误（E1015 关键字）
E20xx  v0.2.3 / v0.2.4 增补        E30xx  类型系统与泛型
E40xx  借用检查与所有权             W0xxx  警告
R00xx  运行时错误                   VASM2xx  VirtualASM 机器错误
```

目录应恰好包含 155 个码。新增语法应复用既有区间（`async` 格式错误用
`E1002`、等待非 `Int` 用 `E3007`、DSL 语法用 `E0603`、并发失败用 `R0017`）；
本版恰好新增三个码：`E3033`、`E3034` 与 `R0018`（第 20 章）。
""")

sec(2, "Annex C (informative) Edition mapping", """
```text
0.2         base language, try/except, classes, pointers, macros, stdlib
0.2.1       believe block, source-level debugger
0.2.2       input, std::py, LKO/Nestle/FlowerLarkin, .lks, ISYU, std::thread
0.2.3       word operators, do/until, guard, defer, is/as?, destructuring
0.2.4       LSP project awareness, lmm, teams, VirtualASM, lambdas, borrow checker
0.2.4-fix1  editor completion and highlighting maintenance
0.2.5-S1    cross-module LSP, std::yml, network extension, config DSL
0.2.5-S2    threads, async/await, std::sched, conformance examples, this spec
0.2.5-S3    LARKIN_ROOT/PROJECT, larkin doc, std::zip
0.2.5-S4    VSCode extension and TextMate highlighting
0.2.5-PR1   interpolation, defaults, bounds, const/static, switch, [Int]()
0.2.5-PR2   contracts, ++/--, [X] stmt, implicit for, _, larkin repl
0.2.5       formal release; PR1 and PR2 consolidated, route change declared
```

Version strings shall be `0.2.5` in `larkin/__init__.py`,
`larkin/project.py`, `stdlib/std/sys.lk` and the documentation, with PEP 440
form `0.2.5` in `pyproject.toml`.
""", "附录 C（资料性）版本对应", """
```text
0.2         基础语言、try/except、类、指针、宏、标准库
0.2.1       believe 块、源码级调试器
0.2.2       input、std::py、LKO/Nestle/FlowerLarkin、.lks、ISYU、std::thread
0.2.3       词运算符、do/until、guard、defer、is/as?、解构
0.2.4       LSP 项目感知、lmm、team、VirtualASM、lambda、借用检查器
0.2.4-fix1  编辑器补全与高亮维护
0.2.5-S1    跨模块 LSP、std::yml、网络扩展、配置 DSL
0.2.5-S2    多线程、async/await、std::sched、一致性示例、本规范
0.2.5-S3    LARKIN_ROOT/PROJECT、larkin doc、std::zip
0.2.5-S4    VSCode 扩展与 TextMate 高亮
0.2.5-PR1   插值、默认参数、特质约束、const/static、switch、[Int]()
0.2.5-PR2   契约、++/--、[X] 语句、隐式 for、_、larkin repl
0.2.5       正式版；合并 PR1 与 PR2，并宣告路线转向
```

版本字符串在 `larkin/__init__.py`、`larkin/project.py`、`stdlib/std/sys.lk` 与
文档中应为 `0.2.5`，`pyproject.toml` 中 PEP 440 形式应为 `0.2.5`。
""")

sec(2, "Annex D (informative) Relationship to the guides", """
This specification is a standards-style rewrite of the documentation set. The
guides remain the recommended reading order for learning the language:
`getting-started.md`, `language-reference.md`, `type-system.md`, `generics.md`,
`brackets.md`, `modules.md`, then `cli.md`, `project-config.md`,
`incremental-build.md` and `stdlib.md`. Version notes under `version/` record
the history; `docs/ARCHITECTURE.md` records the compiler internals.

Where a clause here cites a diagnostic code, `error-codes.md` gives the trigger
and fix text; `messages/*.yml` remains the normative wording. The conformance
examples `examples/syntax-all` and `examples/network-all` are executable
companions to clauses 5 to 15 and clause 18 respectively.
""", "附录 D（资料性）与指南的关系", """
本规范是文档体系的标准体例重写。学习语言时仍推荐按指南顺序阅读：
`getting-started.md`、`language-reference.md`、`type-system.md`、`generics.md`、
`brackets.md`、`modules.md`，随后 `cli.md`、`project-config.md`、
`incremental-build.md` 与 `stdlib.md`。`version/` 下的版本说明记录沿革；
`docs/ARCHITECTURE.md` 记录编译器内部。

本规范引用诊断码处，`error-codes.md` 给出触发条件与修复文本；规范性措辞仍以
`messages/*.yml` 为准。一致性示例 `examples/syntax-all` 与
`examples/network-all` 分别是第 5 至 15 章与第 18 章的可执行配套材料。
""")


def build(lang: str) -> str:
    parts: list[str] = []
    for i, (level, en, body_en, zh, body_zh) in enumerate(S):
        title = en if lang == "en" else zh
        body = body_en if lang == "en" else body_zh
        parts.append("#" * level + " " + title)
        if body:
            parts.append(body)
        if i != len(S) - 1:
            parts.append("")
    return "\n".join(parts) + "\n"


def main() -> int:
    for lang in ("en", "zh"):
        path = ROOT / "docs" / lang / "specification.md"
        path.write_text(build(lang), encoding="utf-8")
        print(f"wrote {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
