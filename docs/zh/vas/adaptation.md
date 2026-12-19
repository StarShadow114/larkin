# VirtualASM ↔ VC784 适配约定

> **适配声明：VirtualASM（`vas` 1.0.0 与 1.0.1）适配 `vc784 >= 1.0.2`。**
> 协议为 `VC784-ADAPT-001` r1p0（由 VirtualCPU-VC784 维护方提出，VirtualASM
> 维护方确认）。本页是 VAS 侧对「适配关系」的记录；映射的规范性语义属于
> VC784 维护方的 TRM 与附录 A，不属于本页。

| | |
|---|---|
| 协议 | `VC784-ADAPT-001` r1p0（已确认） |
| 适配下界 | `vc784 >= 1.0.2` |
| VC784 产品名 | VirtualCPU-VC784 |
| VC784 维护方 | StarShadow114 |
| lmm 包名 | `vc784`（独立第三方包） |
| 规范性来源 | [TRM](https://github.com/StarShadow114/larkin-packages/blob/main/packages/vc784/vc784-1.0.2.lm)、[附录 A](https://github.com/StarShadow114/larkin-packages/blob/main/packages/vc784/vc784-1.0.2.lm)，解包后为 `.larkin-venv/packages/vc784/docs/TRM.md` 与 `docs/APPENDIX_VAS.md` |
| VAS 侧规范节 | [VASM_SPEC.md「与 VC784 的桥接约定」](../../../VASM_SPEC.md) |
| 互验 | `ci/bridge-interop.py` + `ci/bridge-interop.lk` |

## 1. 适配声明与版本下界

VAS 侧适配声明为 `适配 vc784 >= 1.0.2`（VirtualASM 适配 `vc784` 1.0.2 及后续），
钉到 `1.0.2` 同样有效；不使用不带版本下界的「适配 VC784」。已发布的 `vas`
1.0.0 与 1.0.1 均带此下界。VAS 包 README 与
[VASM_SPEC.md](../../../VASM_SPEC.md) 使用同一下界。

`vc784` 是由 StarShadow114 维护的**独立第三方包**，产品名 VirtualCPU-VC784，
TRM 是其架构程序员模型的入口。VAS **不**在 `project.yml`、
`larkin-package.json` 或发布说明中以依赖形式声明 `vc784`，因为 `vc784` 1.0.2
已声明 `vas: "1.0.0"`：反向依赖会成环。版本下界因此写在适配声明本身，
而不是 `packages:` 条目里（第 2.2 条）。

适配声明以 `vas` 1.0.1 发布到 lmm 注册库（对 1.0.0 的兼容性刷新：打包
README 带上本下界与 `vas::runvasfile` 新增项，`StepResult` 与桥接原语不变）。
`vc784` 1.0.2 仍钉 `vas: "1.0.0"`，故互验安装 1.0.0，而
`larkin lmm info vas` 可列出两个版本。

VAS 升级自身版本但未改动桥接相关内容时，下界保持 `1.0.2`（第 2.3 条）。
`vc784` 发布新修订版后，VAS 可在下一版适配声明中更新下界，但旧下界在至少一个
VAS 版本内仍视为已适配（第 2.4 条）。

## 2. 接口契约：职责分工

附录 A.3/A.4 的状态映射（`r0..r15 ↔ X0..X15`、`pc*4 ↔ PC`、`sp*8 ↔ SP`、
`privileged ↔ EL`、`steps ↔ ticks`、`mem[0x100+v] ↔ vectors[v]`）与地址换算规则
是**唯一有效约定**，由 VC784 维护方定义并裁定。VAS 不对其扩展、重命名或重新
解释；需要新映射时走第 7 条流程。本页有意只引用映射，不复制其表格。

VAS 侧职责：

* 保持 `StepResult` 字段（`halted`、`pc`、`steps`、`privileged`、
  `interrupts_enabled`）语义不变，使 `observe_vas(bridge, steps, halted,
  interrupts_enabled)` 能无歧义接收；
* 保持桥接层调用的 `vas::` 原语签名稳定（`reg_read`、`reg_write`、`get_pc`、
  `set_pc`、`get_sp`、`set_sp`、`is_privileged`、`set_privileged`、`step`、
  `mem_read`、`set_interrupt_handler`、`memory_size` 及各执行入口）；
* 不新增与 `ST_*` 冲突却未提供映射的 `VASM2xx` 码（第 4 条）。

验收以附录 A.8 一致性表为准，由 [§5](#5-ci-互验) 的 CI 互验执行；另见
[API 参考](api.md)。

## 3. 文档互引

VAS 侧提到 VC784 的页面均链接到 TRM 与附录 A，不复制寄存器汇总、编码表或
勘误表（原则 3）。[VASM_SPEC.md](../../../VASM_SPEC.md) 的「与 VC784 的桥接约定」
节只放引用与一句职责说明。[VAS 包 README](../../../README.md) 的适配声明处给出
包名 `vc784`、产品名 VirtualCPU-VC784 与 TRM 入口；VC784 侧对称引用 VAS README
与 `VASM_SPEC.md`。

两处对映射数值描述不一致时，以附录 A 为准并触发一次协议修订。依据优先级：
**附录 A（规范性）> 协议条款 > README 描述性文字**。在 `VASM_SPEC.md` 中加入
指向本协议的引用，即构成 `VC784-ADAPT-001` 的生效确认（第 4.4 条）。

## 4. 状态码与错误语义对齐

`VASM2xx` ↔ `ST_*` 登记表由 VC784 维护方在 `VC784-ADAPT-001` 第 4 条维护，
状态码定义见 TRM 6.3。VAS 引用该表作为唯一来源：已登记项为 `VASM203`、
`VASM205`、`VASM206`、`VASM207`、`VASM209`、`VASM210` 与 `VASM211`；待双方确认项
（`VASM204`、`VASM201` / `VASM202` / `VASM212`）不计入一致性断言。新增映射由
双方随协议修订共同登记；未登记码在 VC784 侧按 `ST_FAULT` 或 `ST_UNDEFINED`
处理，并记入勘误。

[错误码参考](errors.md) 指向本节而不重复登记表。CI 互验通过触发并捕获对应的
可捕获 Larkin 错误，覆盖全部已登记项（第 4 条验收）。

## 5. CI 互验

`ci/bridge-interop.py` 是 VAS 侧的桥接互验任务（第 5.1 条）：

1. 用 `larkin lmm add` 安装适配下界 `vc784@1.0.2`，由 lmm 自动安装 `vas` 1.0.0；
2. 从解包后的 `docs/APPENDIX_VAS.md` 读取 §A.8 表与 §A.6 典型用法的期望值，
   VAS 侧不硬编码、不修改期望值（第 5.2 条）；
3. 运行 `ci/bridge-interop.lk`，覆盖 §A.8 与已登记状态码；
4. 断言 `X2=13 halted=true ticks=4` 一类基线值与全部已登记项，并打印
   `bridge interop passed (vc784 >= 1.0.2, ...)`。

该任务接入 [.github/workflows/ci.yml](../../../.github/workflows/ci.yml) 与
`ci/run-tests.sh`。互验失败时阻断发布并按第 7 条发起协商，不得通过放宽断言
绕过（第 5.3 条）；VC784 侧对称保留对 `vas` 1.0.0 的回归验证。

## 6. 署名、归属与包独立性

VirtualCPU-VC784 由 StarShadow114 维护，lmm 包名为 `vc784`，TRM 是规范性入口。
VAS 不把 `vc784` 的源码、文档或接口并入 `vas` 包、Larkin `stdlib` 或 `vas::`
命名空间。正确表述为**「VAS 与 VC784 通过桥接层互操作」**；把 VC784 说成 VAS
的一部分、子模块或内置后端都是错误的（第 6.3 条）。双方互为主机：VC784 依赖
VAS 的架构寄存器组，VAS 由此获得 CPU 侧程序员模型（原则 1）。

## 7. 破坏性变更流程（贡献与发布规范）

本节即验收项 A8 要求的 VAS 贡献/发布规范。

1. VAS 不得在未与 VC784 维护方协商的情况下，修改指令集、寄存器模型、
   `vas::` 公开 API 签名或 `StepResult` 字段语义，导致桥接层失效（第 7.1 条）。
2. 发布破坏性 `vas` 版本之前：以 issue 或 PR 通知 VC784 维护方并说明受影响的
   附录 A 条目；双方确认映射调整与第 4 条登记表更新；留出**至少一个 VC784
   发布周期**的兼容窗口（如 1.0.3）；新 `vas` 版本与对应 `vc784` 修订版的
   适配声明同步更新（第 7.2 条）。
3. 未经上述流程发布的破坏性版本，VC784 可在 TRM 勘误表中标记为「未适配」，
   桥接层保留对旧版本的兼容（第 7.3 条）。
4. 反向对称：VC784 变更附录 A 映射时，同样提前通知 VAS 维护方并留兼容窗口
   （第 7.4 条）。

## 8. 验收清单

| 编号 | 落实位置 |
|---|---|
| A1 `vc784 >= 1.0.2` 下界 | §1、VAS README、[VASM_SPEC.md](../../../VASM_SPEC.md) |
| A2 附录 A 为映射唯一来源 | §2、§3 |
| A3 `VASM_SPEC.md` 桥接约定节 | §3 |
| A4 链接 TRM 与附录 A，无复制 | §3、§1 |
| A5 第 4 条登记表持续维护 | §4 |
| A6 CI 互验断言与 A.8 一致 | §5 |
| A7 署名、包名、独立性表述 | §6、§1 |
| A8 破坏性变更流程写入发布规范 | §7 |

## 9. 另见

* [VASM_SPEC.md](../../../VASM_SPEC.md) —— 内部实现规范，含桥接约定节。
* [VAS API 参考](api.md) —— `StepResult` 与稳定的 `vas::` 原语。
* [错误码](errors.md) —— `VASM2xx` 与状态码对齐说明。
* [VirtualASM 索引](index.md) —— 包概览与文档地图。
* [v0.2.5 新特性](../version/v0.2.5.md) —— 记录本次适配的版本说明。
