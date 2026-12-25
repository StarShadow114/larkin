# 与 C / C++ 互操作

Larkin 在**两条编译器线**上都能与 C 交流，且不以牺牲现有生态为代价。
Python 线通过 `std::py` 与 Python 标准库的 `ctypes` 加载已构建好的共享库；
C++ 线则产出 ELF 可重定位目标文件，交给常规 C 工具链链接成原生程序。

## 1. 两条路径，同一套 ABI

| | Python 线（`./bin/larkin`） | C++ 线（`larkin-cpp`） |
|---|---|---|
| 入口 | `import std::C` | `extern "C" fn name(...) -> T` |
| 机制 | `std::py` + `ctypes` | ELF64 ET_REL + 系统链接器 |
| 产物 | 虚拟机运行 | 原生可执行文件或内核 |
| 需要 C 编译器 | 否（只需 `.so`） | 是，用于链接步骤 |

两边遵循同样的 C 整数/指针约定。Python 线上用户所写的语言没有任何变化，
`std::py` 也没有被移除。

## 2. Python 线的 `std::C`

`stdlib/std/C.lk` 是一个普通的 Larkin 模块。它通过现有桥接封装 `ctypes`，
因此既不引入第三方依赖，也不新增内建函数：

```larkin
export fn load(path: Str) -> Any
export fn symbol(lib: Any, name: Str) -> Any
export fn argtypes(target: Any, types: [Any]) -> Void
export fn call_i64(target: Any, args: [Any]) -> Int
export fn abs(value: Int) -> Int
```

`load` 调用 `ctypes.CDLL`，`symbol` 即 `getattr`，`argtypes` 设置 C 参数
类型，`call_i64` 先声明 64 位返回值再经 `py::call_value` 调用。最小示例：

```larkin
import std::C

fn main() -> Void {
    println(str(C::abs(-42)))   // 42，来自 libc 的 abs
}
```

`C::abs` 加载 `libc.so.6`，把 `c_int64` 设为参数与返回值类型，再调用该 C
函数，结果以 Larkin `Int` 返回。CI 用 `cpp/tests/c-bridge/py_smoke.lk`
验证这一点。

## 3. C++ 线的 `extern "C" fn`

不带函数体的声明把符号标记为属于 C ABI：

```larkin
extern "C" fn c_add(a: Int, b: Int) -> Int
extern "C" fn c_show(value: Int) -> Void

fn main() -> Void {
    c_show(c_add(20, 22))
}
```

检查器把名字记为 `extern_c`，代码生成产出带 `extern::` 前缀的 `CALL`，
`emit-obj` 再把它变成 `call rel32` 加一条 `R_X86_64_PLT32` 重定位。
`extern` 在词法流里仍是标识符，因此冻结的 Python 基准 `dump-tokens`
输出不受影响。

## 4. `emit-obj` 与链接器

```sh
larkin-cpp emit-obj cpp/tests/c-bridge/main.lk -o main.o
gcc -c -O2 cpp/tests/c-bridge/bridge.c -o bridge.o
gcc bridge.o main.o -o cbridge
./cbridge            # c_show: 42
```

目标文件是 ELF64 `ET_REL` / `EM_X86_64`，含 `.text`、`.rodata`、
`.rela.text`、`.symtab`、`.strtab` 与 `.shstrtab`。它导出 `larkin_main`
（`STT_FUNC`、全局），把 `c_add` / `c_show` 声明为未定义全局符号，并使用
两类重定位：

`R_X86_64_64`（类型 1）用于指向 `.rodata` 的 `movabs` 立即数，以节符号
加偏移作 addend；`R_X86_64_PLT32`（类型 4）用于指向外部符号的
`call rel32`，addend 为 `-4`。

调用遵循 SysV AMD64：最多四个整数参数依次放 `rdi`、`rsi`、`rdx`、`rcx`，
`call` 前栈按 16 字节对齐，返回值在 `rax`。`larkin_main` 以普通 `ret`
结束，而不是 `SYS_exit`，因此控制权回到 C 的 `main`。

## 5. 类型映射

| Larkin | C | 说明 |
|---|---|---|
| `Int` | `int64_t` | 前四个参数走寄存器 |
| `Bool` / `Char` | 整数 | 折叠后的值 |
| `Str` | `const char *` | `.rodata` 中 NUL 结尾 |
| `Void` | `void` | 不使用返回值 |
| `Any` | 不透明句柄 | 仅 Python 线 ctypes |

Python 线支持的返回路径是 `call_i64`；C++ 线虽由检查器记录外部声明的
返回类型，AOT 子集尚不把任意 C 返回值转换成 Larkin 值。

## 6. 边界

C++ 互操作路径目前支持常量参数、每次外部调用最多四个整数参数、
`.rodata` 中的字符串常量，以及通过 `SYS_write` 直接打印。自定义函数体、
局部量、控制流、结构体按值传递、回调、变参和 C++ 名字改编都不在该
子集内；`emit-elf` 仍为先前六个目标生成零依赖的独立可执行文件。
C 调用发生在虚拟机之外：没有边界检查、没有诊断、也没有崩溃隔离，
因此只应加载可信的库。

阶段历史见 [v0.3.1 新特性](version/v0.3.1.md)，其余模块见
[标准库](stdlib.md)。
