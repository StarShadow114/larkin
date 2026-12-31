# osdev —— 裸机 OS 启动库

`std::osdev` 把每种裸机架构开头都要做的启动前奏封装起来，于是用 Larkin 写
操作系统不需要链接脚本、汇编桩或 C 运行时。它就是一个普通标准库模块：
Python 0.2.5 虚拟机在 stdout 上模拟这些钩子，C++ AOT 线则把它们落成
按架构区分的真实机器码。

## 1. 为什么需要 osdev

写死在后端里的启动工作因目标而异 —— i386 multiboot + COM1 与 AArch64
QEMU `virt` + PL011 完全不同 —— 但在 OS 作者眼里是一样的：建栈、关中断、
让串口就绪、跑内核、停机。`osdev` 就是这份契约，在 `stdlib/std/osdev.lk`
里只声明一次；各 AOT 后端负责给出对应架构的指令。

## 2. 2 文件、8 行的 OS

`examples/osdev-tiny/` 是参考 OS，只有两个手写的源文件和八行入口：

```lk
import std::osdev

fn main() -> Void {
    osdev::boot()
    osdev::serial("larkin os / osdev")
    osdev::serial(osdev::arch())
    osdev::halt()
}
```

第二个文件 `osdev.config.lk` 声明裸机目标、QEMU 命令和 `stdlib = "osdev"`：

```lk
config {
    name = "osdev-tiny"
    entry = "src/main.lk"
    output = "build/osdev-tiny.elf"

    bare {
        target = "bare-amd64"
        qemu = "qemu-system-x86_64 -m 64 -kernel {elf} -nographic -serial mon:stdio"
        serial = "com1"
        stdlib = "osdev"
    }
}
```

## 3. boot() 封装了什么

| 钩子 | i386 multiboot（bare-amd64） | AArch64 virt（bare-arm64） |
|---|---|---|
| 栈 | `mov esp, imm32` | `movz/movk` + `mov sp, x3` |
| 中断 | `cli` | `msr DAIFSet, #0x3` |
| 串口 | `mov edx, COM1`（0x3F8） | `movz x2, PL011`（0x09000000） |
| 停机 | `cli; hlt; jmp .` | `wfe; b .` |

`osdev::boot()` 与 `osdev::halt()` 降级为 `builtin::_osdev_boot` /
`builtin::_osdev_halt`；`osdev::arch()` 通过 `builtin::_osdev_arch` 变成
编译期目标名（`amd64`、`bare-amd64`、`bare-arm64`……）。在宿主 VM 上这三者
分别是空操作、`host` 与空操作。

## 4. API

| 函数 | 含义 |
|---|---|
| `boot()` | 执行架构启动前奏 |
| `arch() -> Str` | 编译期架构名 |
| `serial(text: Str)` | 向启动控制台打印一行 |
| `halt()` | 进入架构停机循环 |

`serial` 是宿主中立的 `println` 别名：裸机目标上走 UART，宿主上走 stdout，
所以同一份源码对两条线都是有效基准。

## 5. 为六个目标构建

```sh
./bin/larkin run examples/osdev-tiny/src/main.lk   # 宿主 VM 基准
cpp/build/larkin-cpp emit-kernel examples/osdev-tiny/src/main.lk --target amd64 -o os.elf
cpp/build/larkin-cpp emit-kernel examples/osdev-tiny/src/main.lk --target bare-amd64 -o os-bare.elf
cpp/build/larkin-cpp emit-elf examples/osdev-tiny/src/main.lk --target bare-arm64 -o os-arm.elf
cpp/build/larkin-cpp build examples/osdev-tiny --bare
cpp/build/larkin-cpp emit-asm examples/osdev-tiny/src/main.lk -o os.s
```

在 GitHub Actions 上，`qemu-system-x86_64` 启动 multiboot 映像，
`qemu-system-aarch64 -M virt` 启动 AArch64 映像；两路串口输出都与冻结的
Python VM 输出比对，只有架构名那一行按目标改写。

## 6. 预算闸门

`ci/osdev-budget.py` 用机器守住这条承诺：最多 3 个手写文件、20 行源码、
配置里声明 `bare.stdlib = "osdev"`、一份 VM 基准、六个目标检查，有模拟器就
真用 QEMU 启动。它接入 `ci/run-tests.sh` 与 Actions 的 `cpp` job，x86-64
和原生 AArch64 两个 runner 都会跑。

## 7. 诚实边界

`osdev` 目前覆盖启动、控制台与异常表层，尚未提供页表、中断控制器
或帧缓冲；`bare.framebuffer` 已在配置 schema 里声明但还没接后端。AOT 异常
仍限同帧，C++ 线出的仍是单一链接映像而非多模块内核。这些是后续阶段，
不是预算里藏起来的失败项。

## 8. 架构分包

`stdlib/std/osdev/` 下每个 ISA 一个分包 —— `amd64.lk`、`amd32.lk`、
`arm64.lk`、`arm32.lk` —— 声明该架构的 OS 必做的东西。四者导出同样的八个
十二个函数（`uart_init`、`uart_putc`、`pmm_alloc`、`vmm_map`、`mmu_init`、
`exceptions_init`、`panic`、`halt`、`mmio_write`、`mmio_read`、`fb_init`、
`fb_put`）以及架构常量（`UART_BASE`、`PAGE_SIZE`、`FB_BASE`、
`IDT_ENTRIES` / `VECTOR_SLOTS`）。父模块 `std::osdev` 再导出同一套接口，
所以 OS 作者只写一次 `osdev::uart_putc(ch)`，由 `bare.target` 决定最终出现
哪些指令；想直接用常量时 `import std::osdev::arm64` 也一样可用。

| 组件 | amd64 / amd32 | arm64 / arm32 |
|---|---|---|
| UART | 16550 COM1 `0x3F8`，端口 I/O | PL011 `0x09000000`，MMIO |
| 异常表 | 6 字节 IDTR + 256 个 IDT 门，`lidt` | 16×128B VBAR_EL1 表，`msr vbar_el1` |
| Panic | COM1 打印 `panic: <msg>` 后 `cli; hlt` | PL011 同样打印后 `wfe; b .` |

`ci/osdev-isa.py` 守住这份契约：四个分包在两条线上都能解析、导出同一套
API，每个函数体都降级成声明的 builtin；AArch64 的系统寄存器与 MMIO 指令字
由 ARM 编码规则推导，而不是直接相信字面量。它还会检查映像里的 IDTR
描述符与 2 KiB 对齐的 VBAR_EL1 表，并为两个裸机目标编译组件级、帧缓冲
与 mm 三套程序（Actions 上真用 QEMU 核对串口）。

12 个 hook 现在在两个裸机后端上全部落地；`boot()` 自动执行 UART 与异常表
前奏。

## 9. 运行时 MMIO、帧缓冲与真实中断门

每个分包新增 `mmio_write(addr, val)`、`mmio_read(addr)`、`fb_init()` 与
`fb_put(row, col, ch, attr)`，外加 `FB_BASE`。它们是运行时物理地址操作，
不是编译期常量：

| Hook | bare-amd64 (i386) | bare-arm64 (AArch64) |
|---|---|---|
| `mmio_write` | `mov [edx], eax` | `str x0, [x1]` |
| `mmio_read` | `mov eax, [eax]` | `ldr x0, [x0]` |
| `fb_init` | `rep stosd` 清 80×25 VGA | 空操作（PL011 即终端） |
| `fb_put` | 运行时算 `(attr<<8)|ch` 写 `0xB8000` | `strb w1, [x2]` 到 PL011 |

256 个 IDT 门不再是全 0 占位：每个都是指向表尾 `cli; hlt; jmp .` 桩的
真实 0x8E 中断门，`exceptions_init` 还会先把 8259 PIC 重映射（IRQ0-7 到
0x20、IRQ8-15 到 0x28）再屏蔽全部中断线。`cpp/tests/osdev/fb.lk` 是差分
语料 —— 一份源码、两个架构、VM 镜像输出、指令字校验与 Actions 上的 QEMU
串口核对。`examples/osdev-tiny/` 的参考 OS 始终维持 2 文件 / 8 行。

## 10. AArch64 内存管理

`bare-arm64` 现在把三个 mm hook 降级为真实 EL1 系统寄存器代码，OS 不用
离开 Larkin 就能分配页帧、写页表项、开启 MMU：

| Hook | 降级结果 |
|---|---|
| `pmm_alloc` | 暂存 RAM 里的 bump 计数器，返回 `n*4096` |
| `vmm_map` | 运行时 `(va>>30)&511` 求索引，真写 1 GiB 块描述符 |
| `mmu_init` | 建 L0/L1 恒等映射，`msr ttbr0_el1` / `tcr_el1` / `mair_el1`，`mrs`+`orr`+`msr sctlr_el1`，`isb` |

层级是 `0x400F0000` 的 0 级表，首项指向 `0x400F1000` 的 1 级表（512 个
1 GiB 块描述符）；`mmu_init` 为 `0x40000000` 的内核 RAM 装一个固定恒等块，
且不覆盖 `vmm_map` 写下的低 1 GiB 表项，所以 `SCTLR_EL1.M` 打开后 PL011
串口仍可访问。`TCR_EL1` 为 `0x3510`（T0SZ=16，4 KiB 粒度）。暂存地址都是
固定 4 KiB 对齐 QEMU `virt` RAM，因此单函数 `emit-elf` 路径即可工作，
无需堆或内核模式后端。
`cpp/tests/osdev/mm64.lk` 是差分语料；`ci/osdev-isa.py` 按 A64 编码规则
推导每个系统寄存器指令字、检查映像并在 Actions 上用 QEMU 真启动。
i386 的 mm 仍走 `emit-kernel` 路径（`KernelBareAmd64Backend`），那里才有
真实堆。
