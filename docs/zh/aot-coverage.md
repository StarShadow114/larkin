# AOT / 虚拟机操作码覆盖率

本页由 `tools/gen-opcodes.py` 从 `spec/opcodes.yml` 生成。AOT 列根据 `cpp/src/elf.cpp` 中 `Translator::run` 的 `case` 标签自动推导，不维护第二份人工清单。

## 1. 快照

| 指标 | 数值 |
|---|---|
| Declared opcodes | 83 |
| Implemented in the AOT translator | 32 |
| Remaining gap | 51 |
| L0 opcodes required by the AOT contract | 32 |
| L0 / L1 / L2 | 32 / 25 / 26 |

## 2. 分层覆盖

### L0 — 整数、控制流与调用

32/32 已实现

编号 | 操作码 | 操作数 | 栈效应 | 类型 | AOT
|---|---|---|---|---|---|
| 0 | `HALT` | — | 0→0 | any | yes |
| 1 | `CONST` | const | 0→1 | any | yes |
| 2 | `NIL` | — | 0→1 | any | yes |
| 3 | `POP` | — | 1→0 | any | yes |
| 4 | `DUP` | — | 1→2 | any | yes |
| 5 | `SWAP` | — | 2→2 | any | yes |
| 6 | `LOAD_LOCAL` | local | 0→1 | any | yes |
| 7 | `STORE_LOCAL` | local | 1→0 | any | yes |
| 20 | `CALL` | call,u | n→1 | any | yes |
| 22 | `RETURN` | — | 1→0 | any | yes |
| 23 | `JUMP` | target | 0→0 | any | yes |
| 24 | `JUMP_IF_FALSE` | target | 1→0 | bool | yes |
| 25 | `JUMP_IF_TRUE` | target | 1→0 | bool | yes |
| 26 | `ADD` | — | 2→1 | int | yes |
| 27 | `SUB` | — | 2→1 | int | yes |
| 28 | `MUL` | — | 2→1 | int | yes |
| 29 | `DIV` | — | 2→1 | int | yes |
| 30 | `MOD` | — | 2→1 | int | yes |
| 32 | `NEG` | — | 1→1 | int | yes |
| 33 | `NOT` | — | 1→1 | bool | yes |
| 34 | `BITNOT` | — | 1→1 | int | yes |
| 35 | `EQ` | — | 2→1 | bool | yes |
| 36 | `NE` | — | 2→1 | bool | yes |
| 37 | `LT` | — | 2→1 | bool | yes |
| 38 | `LE` | — | 2→1 | bool | yes |
| 39 | `GT` | — | 2→1 | bool | yes |
| 40 | `GE` | — | 2→1 | bool | yes |
| 41 | `BITAND` | — | 2→1 | int | yes |
| 42 | `BITOR` | — | 2→1 | int | yes |
| 43 | `BITXOR` | — | 2→1 | int | yes |
| 44 | `SHL` | — | 2→1 | int | yes |
| 45 | `SHR` | — | 2→1 | int | yes |

### L1 — 聚合类型、全局量与分配

0/25 已实现

编号 | 操作码 | 操作数 | 栈效应 | 类型 | AOT
|---|---|---|---|---|---|
| 8 | `MAKE_ARRAY` | u | n→1 | any | no |
| 9 | `INDEX` | — | 2→1 | any | no |
| 10 | `INDEX_SET` | — | 3→0 | any | no |
| 11 | `SLICE` | flags | flags→1 | any | no |
| 12 | `MAKE_TUPLE` | u | n→1 | any | no |
| 13 | `TUPLE_GET` | u | 1→1 | any | no |
| 14 | `MAKE_STRUCT` | name,u | n→1 | any | no |
| 15 | `FIELD_GET` | u | 1→1 | any | no |
| 16 | `FIELD_SET` | u | 2→0 | any | no |
| 17 | `MAKE_ENUM` | name,tag,u | n→1 | any | no |
| 18 | `ENUM_TAG` | — | 1→1 | any | no |
| 19 | `ENUM_GET` | u | 1→1 | any | no |
| 21 | `CALL_VALUE` | u | n→1 | any | no |
| 31 | `POW` | — | 2→1 | int | no |
| 46 | `CAST` | cast | 1→1 | any | no |
| 47 | `UNWRAP` | — | 1→1 | any | no |
| 48 | `ITER_NEW` | — | 1→1 | any | no |
| 49 | `ITER_NEXT` | target | 1→2 | any | no |
| 50 | `MAKE_RANGE` | — | 2→1 | any | no |
| 51 | `JUMP_IF_NOT_NIL` | target | 1→0 | any | no |
| 52 | `GLOBAL_GET` | call | 0→1 | any | no |
| 53 | `GLOBAL_SET` | call | 1→0 | any | no |
| 54 | `LAZY_GET` | call,call | 0→1 | any | no |
| 59 | `NEW_CLASS` | name | n→1 | any | no |
| 60 | `CALL_METHOD` | call,u | n→1 | any | no |

### L2 — 运行时服务（trait、闭包、异常、async）

0/26 已实现

编号 | 操作码 | 操作数 | 栈效应 | 类型 | AOT
|---|---|---|---|---|---|
| 55 | `RAISE` | — | 1→0 | any | no |
| 56 | `ERROR_KIND` | — | 1→1 | any | no |
| 57 | `ERROR_CODE` | — | 1→1 | any | no |
| 58 | `ERROR_FIELD` | call | 2→1 | any | no |
| 61 | `LADD` | — | 2→1 | int | no |
| 62 | `LSUB` | — | 2→1 | int | no |
| 63 | `LMUL` | — | 2→1 | int | no |
| 64 | `LDIV` | — | 2→1 | int | no |
| 65 | `LMOD` | — | 2→1 | int | no |
| 66 | `LPOW` | — | 2→1 | int | no |
| 67 | `LNEG` | — | 1→1 | int | no |
| 68 | `LBITAND` | — | 2→1 | int | no |
| 69 | `LBITOR` | — | 2→1 | int | no |
| 70 | `LBITXOR` | — | 2→1 | int | no |
| 71 | `LSHL` | — | 2→1 | int | no |
| 72 | `LSHR` | — | 2→1 | int | no |
| 73 | `LBITNOT` | — | 1→1 | int | no |
| 74 | `ADDR_LOCAL` | local | 0→1 | any | no |
| 75 | `ADDR_GLOBAL` | call | 0→1 | any | no |
| 76 | `LOAD_PTR` | — | 1→1 | any | no |
| 77 | `STORE_PTR` | — | 2→0 | any | no |
| 78 | `ADDR_FIELD` | u | 1→1 | any | no |
| 79 | `TYPE_IS` | type | 1→1 | any | no |
| 80 | `SAFE_CAST` | type | 1→1 | any | no |
| 81 | `MAKE_CLOSURE` | call,u | n→1 | any | no |
| 82 | `ASSERT` | name | 1→0 | any | no |

## 3. 剩余差集

下列每一项在 Python 虚拟机中可用，但 AOT 翻译器中没有对应 `case`。`ci/aot-parity.py` 每次构建都会重新计算该集合。

- **L1**: `MAKE_ARRAY`, `INDEX`, `INDEX_SET`, `SLICE`, `MAKE_TUPLE`, `TUPLE_GET`, `MAKE_STRUCT`, `FIELD_GET`, `FIELD_SET`, `MAKE_ENUM`, `ENUM_TAG`, `ENUM_GET`, `CALL_VALUE`, `POW`, `CAST`, `UNWRAP`, `ITER_NEW`, `ITER_NEXT`, `MAKE_RANGE`, `JUMP_IF_NOT_NIL`, `GLOBAL_GET`, `GLOBAL_SET`, `LAZY_GET`, `NEW_CLASS`, `CALL_METHOD`
- **L2**: `RAISE`, `ERROR_KIND`, `ERROR_CODE`, `ERROR_FIELD`, `LADD`, `LSUB`, `LMUL`, `LDIV`, `LMOD`, `LPOW`, `LNEG`, `LBITAND`, `LBITOR`, `LBITXOR`, `LSHL`, `LSHR`, `LBITNOT`, `ADDR_LOCAL`, `ADDR_GLOBAL`, `LOAD_PTR`, `STORE_PTR`, `ADDR_FIELD`, `TYPE_IS`, `SAFE_CAST`, `MAKE_CLOSURE`, `ASSERT`

## 4. 同步工作流

1. 只改 `spec/opcodes.yml` 中的一项——指令集的唯一事实来源。
2. 运行 `python3 tools/gen-opcodes.py`，C++ 枚举、元数据表与中英双语报告自动重写。
3. `ci/aot-parity.py` 会校验虚拟机表、C++ 代码生成枚举与必需的 L0 `case` 是否与规格一致。
4. 在 `cpp/src/elf.cpp` 补上缺失的 `case`，下次运行报告与差集自动缩小。

依赖宿主的模块（`std::py`、网络、文件系统）在 `no_std` 下按目标裁剪；同步契约覆盖的是核心语言语义。
