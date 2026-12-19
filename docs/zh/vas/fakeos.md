# FakeOS：从 VirtualASM 引导 Larkin 内核

FakeOS 是 VirtualASM 的参考用法：**用虚拟汇编编写的引导加载器**（`.vas`）启动机器、切换到
特权模式，并调用**用 Larkin 编写的内核**。两侧通过 `vas::export` 与 `CALL_LK` 构建的共享
符号表对接。

## 1. 思路

* 引导加载器是普通的 VirtualASM 程序：`SET_SP` 选择栈，`PRIV_ON` 保持特权，
  `CALL_LK kernel_main` 进入内核，最后以 `HALT` 结束。
* 内核是一个 Larkin 模块：`import vas`、导出的入口函数 `kernel_main`，以及一个空的 `main`
  使该模块本身也是合法的 Larkin 程序。
* `vas::export("kernel_main", kernel_main)` 以名称发布 Larkin 函数；`CALL_LK kernel_main`
  同步调用它且不传参数。内核可以通过 Larkin 的 `println` 输出、读写 VirtualASM 寄存器与
  内存，并用 `vas::halt()` 停止机器。
* 驱动（`demo/run.py`）编译内核、捕获 Larkin VM 的输出、注册 `kernel_main` 并运行汇编后的
  引导加载器。

## 2. 演示布局

```text
demo/
  boot.vas     VirtualASM bootloader
  kernel.lk    Larkin kernel (import vas; export fn kernel_main; vas::halt())
  run.py       stdlib-only Python driver
```

从仓库根目录运行：

```bash
python3 demo/run.py
```

驱动以状态码 `0` 退出，并打印内核输出的那一行。

## 3. `boot.vas`

```text
; demo/boot.vas — FakeOS bootloader
SET_SP 65536           ; 栈位于默认 65536 字内存的顶部
PRIV_ON                ; 确保处于特权模式
CALL_LK kernel_main    ; 把控制权交给 Larkin 内核（同步）
HALT                   ; 内核返回后停止机器
```

* `SET_SP 65536` 把栈设在默认 65536 字内存的顶部（栈向下增长）。任何合法的栈指针都可以；
  使用中断的内核应让栈与数据避开 `0x100`–`0x1FF` 的向量表。
* `PRIV_ON` 确保特权模式（VM 初始即特权，因此这句显式表达意图，并让引导路径在
  `start_privileged=False` 配置下也保持正确）。
* `CALL_LK kernel_main` 查找已导出的符号并同步调用它。回调在 Python/Larkin 一侧运行；
  `CALL_LK` 是特权的。
* 如果内核正常返回，`HALT` 结束引导程序。当内核自己调用 `vas::halt()` 时，机器已经停止，
  引导加载器的 `HALT` 不会执行。

## 4. `kernel.lk`

```larkin
import vas

export fn kernel_main() -> Void {
    println("FakeOS kernel: hello from Larkin")
    vas::halt()
}

fn main() -> Void {
    // 常规 `larkin run` / `larkin build` 的入口。FakeOS 引导路径
    // 改为通过 CALL_LK 调用 kernel_main。
}
```

* `export` 让 `kernel_main` 对 `vas::export` 和其他模块可见。
* `vas::halt()` 立即停止当前活动的 VirtualASM VM，此时引导加载器的 `HALT` 不会执行；若内核
  直接返回，`CALL_LK` 返回到 VirtualASM，由引导加载器的 `HALT` 结束执行。
* `fn main() -> Void {}` 让该模块保持为普通 Larkin 程序，因此 `larkin check` 与 `larkin
  build` 无需特殊处理。

## 5. `run.py`

`demo/run.py` 是仅使用标准库的 Python 脚本，可离线运行。它执行以下步骤：

1. 把仓库根目录加入 `sys.path`（相对于 `__file__`）。
2. 把本地 `libraries/VirtualASM` 打包为 `vas` 1.0.1，写入临时本地注册表
   （`index.json` + `packages/vas/vas-1.0.1.lm`），因此演示不需要网络。
3. 创建临时项目，包含 `kernel.lk` 和 `project.yml`（`packages: vas: "1.0.1"`、
   `lmm.registry` 指向该本地注册表、`lmm.venv: .larkin-venv`），然后通过 `larkin.project`
   / `larkin.build` 编译——这是正常的 Larkin 流水线，不是另一套编译器。
4. 为编译后的 bundle 创建捕获 stdout 的 `larkin.vm.VM`，找到编译后的入口
   `*::kernel_main`，并创建 `larkin.vas.VM`。
5. 用 `machine.export("kernel_main", ...)` 注册内核回调，汇编 `demo/boot.vas`、运行它，
   并检查引导加载器已停止。
6. 打印内核捕获到的行并以 `0` 退出。

驱动的 VirtualASM 部分很小：

```python
from pathlib import Path
from larkin.vas import VM, assemble

machine = VM()
machine.export("kernel_main", lambda: kernel.run_function(entry, []))
boot = assemble(Path("demo/boot.vas").read_text(encoding="utf-8"))
state = machine.run(boot)
print(state.halted)          # True
```

回调是不接收参数的 Python 可调用对象：它在捕获 stdout 的内核 VM 上执行编译后的 Larkin
`kernel_main`，而内核中的 `vas::halt()` 停止这个 VirtualASM 实例。同样的注册也可以在
Larkin 代码中完成——纯 Larkin 的 FakeOS 宿主完全不需要 Python：

```larkin
import vas

export fn kernel_main() -> Void {
    println("FakeOS kernel: hello from Larkin")
    vas::halt()
}

fn main() -> Void {
    vas::export("kernel_main", kernel_main)
    let boot = "SET_SP 65536\nPRIV_ON\nCALL_LK kernel_main\nHALT\n"
    let result = vas::exec(boot)
    println("halted=" + str(result.halted) + " steps=" + str(result.steps))
}
```

## 6. 运行与扩展演示

* 纯 Larkin 宿主可以用 `vas::runvasfile("boot.vas")` 直接从文件引导，不必把源码粘贴进
  `vas::exec`（先用 `vas::export` 注册 `kernel_main`）。
* 在仓库根目录（或任意目录）运行 `python3 demo/run.py`，会本地打包 `vas` 包、编译内核、
  引导它、打印内核行（例如 `FakeOS kernel: hello from Larkin`）并以 `0` 退出。
* 要添加第二个内核入口，在 `kernel.lk` 中导出它（`export fn ...`），用
  `machine.export("name", ...)` 注册（纯 Larkin 宿主中用 `vas::export`）；在 `boot.vas` 中
  用 `CALL_LK name` 调用。
* 中断驱动的内核：用 `set_interrupt_handler`/`STORE` 注册处理程序、用 `EI` 开启中断、用
  `inject_interrupt` 排队中断；见 [interrupts.md](interrupts.md)。这些操作要在 `load`
  **之后**、`resume` 之前进行：`vas::run(program)` 会重新加载程序并清除处理程序与挂起
  中断，因此在 Larkin 中请依次调用 `vas::load(p)` →
  `vas::set_interrupt_handler(...)` / `vas::inject_interrupt(...)` → `vas::resume()`。
* 汇编逐步讲解见 [primer.md](primer.md) 以及 `vas` 包中打包的完整 `docs/ASM-PRIMER.md`。

## 7. 另见

* [index.md](index.md) —— 用途、架构、安装。
* [api.md](api.md) —— `vas::export`、`call_larkin`、`VM.export`。
* [instructions.md](instructions.md) —— `SET_SP`、`PRIV_ON`、`CALL_LK`、`HALT`。
* [interrupts.md](interrupts.md) —— 向量表与 `IRET`。
* [errors.md](errors.md) —— `CALL_LK` 非特权执行时的 `VASM210`，符号缺失时的 `VASM211`。
