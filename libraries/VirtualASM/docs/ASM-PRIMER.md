# VirtualASM 汇编速成

> 写给准备用 VirtualASM 写模拟操作系统（FakeOS）的 Larkin 开发者。
> 不需要任何汇编基础：我们从零开始，边写边跑，最后做出一个能启动 Larkin 内核的迷你引导程序。

VirtualASM 是 Larkin VM 里的一个小型虚拟汇编机：`vas::` 提供在 Larkin VM 内执行虚拟汇编的能力，用于构建模拟操作系统、教学演示、以及需要底层指令控制的场景。**它不是通用编程接口，不提供沙箱隔离保证**——它是一个模拟器，用来学习和搭建 FakeOS，不是安全边界，不要拿它运行不受信任的代码。

配套参考：

* `README.md`：完整的 API、指令表、中断/特权规则、错误码表。
* 本速成：按“能跑起来”的顺序带你走一遍。

---

## 1. 先认识这台机器

可以先把 VirtualASM 想成一台非常小的 CPU：

| 部件 | 默认配置 | 说明 |
|---|---|---|
| 寄存器 | 16 个：`r0`..`r15` | 每个 64 位有符号整数，初始 0。汇编器语法上接受 `r0..r65535`；执行到寄存器下标超出实际寄存器数（默认 16）的指令会报 `VASM206` |
| 内存 | 65536 个字 | **按字寻址**（不是按字节），地址 `0..65535`，每格也是 64 位有符号整数，初始 0 |
| 栈指针 SP | 初始 `65536` | 它就是“内存里的一个地址”，栈向低地址生长（`PUSH` 时 `sp -= 1`） |
| 程序计数器 PC | 初始 `0` | **指令下标**（第几条指令），不是内存地址 |
| 比较标志 cmp_flag | 初始 `0` | 只能被 `CMP` 改写：`-1`（小于）/ `0`（等于）/ `1`（大于） |
| 步数上限 | 1,000,000 | 每执行一条指令计 1 步（`HALT` 本身也算 1 步） |
| 特权模式 | 初始为开 | 某些指令只能在特权模式执行 |
| 中断开关 IF | 初始为关 | 外部中断排队，`IF` 打开时才会被投递 |

记住三个重要数字：

* **整数都是 64 位有符号数**，溢出会“回绕”（wrap around），不会报错。
* **PC / 标签地址都是指令下标**（第 0 条、第 1 条……），不是内存地址。
* **栈和普通内存是同一片内存**：默认 SP 从 65536 往下长，你写的数据、向量表都在这片内存里，需要自己规划别打架（后面会讲）。

### 1.1 源文件长什么样

* 一行一条指令；空行随便写。
* `;` 或 `#` 到行尾是注释。
* 标签写成 `名字:`，可以单独一行，也可以写在指令前面：

  ```text
  start: MOVI r0, 1
  loop:
      ADD r0, r0, r0
      JMP loop
  ```

* 指令名和寄存器名**不区分大小写**（`MOVI` 和 `movi`、`r0` 和 `R0` 都行）；**标签区分大小写**。标签名只能用字母、数字、下划线，且不能以数字开头。
* 数字可以直接写十进制，也可以写 `0x` 十六进制，可以带负号：`-5`、`0x100`、`-0x10`。范围是 64 位有符号整数。

---

## 2. 第一条程序

先不折腾输入输出，算 `6 * 7`：

```asm
MOVI r0, 6
MOVI r1, 7
MUL r2, r0, r1
HALT
```

在 Larkin 里跑它：

```larkin
import vas

fn main() -> Void {
    let result = vas::exec("MOVI r0, 6\nMOVI r1, 7\nMUL r2, r0, r1\nHALT\n")
    println("halted=" + str(result.halted) + " steps=" + str(result.steps))
    println("r2=" + str(vas::reg_read(2)))
}
```

输出：

```text
halted=true steps=4
r2=42
```

解释一下：

* `vas::exec(source)` = 先汇编 `source`，再从 PC=0 开始执行，直到 `HALT`。
* 4 条指令各算一步，所以 `steps=4`（`HALT` 也算一步）。
* `vas::reg_read(2)` 读取寄存器 `r2` 的最终值 42。
* `result` 是一个 `StepResult`，字段有 `halted / pc / steps / privileged / interrupts_enabled`。

> 小提示：VirtualASM **没有** `PRINT` 或输入指令。想输出文字，就通过 `CALL_LK` 调 Larkin 函数
> （第 8 节）；调试时也可以用 `vas::reg_read` / `vas::mem_read` 从外面看状态。

---

## 3. 数据加工：MOVI、算术与位运算

一条指令最多三个寄存器操作数，格式是“目的寄存器在前”：

| 指令 | 写法 | 效果 |
|---|---|---|
| `MOVI` | `MOVI rD, imm` | `rD = 立即数` |
| `MOV` | `MOV rD, rS` | 复制寄存器 |
| `ADD` `SUB` `MUL` | `ADD rD, rA, rB` 等 | `rD = rA + rB` / `-` / `*` |
| `DIV` | `DIV rD, rA, rB` | `rD = rA / rB`，向零截断；`rB == 0` 报 `VASM202` |
| `MOD` | `MOD rD, rA, rB` | `rD = rA % rB`，符号跟着被除数；`rB == 0` 报 `VASM202` |
| `AND` `OR` `XOR` | `AND rD, rA, rB` 等 | 按位与 / 或 / 异或 |
| `NEG` | `NEG rD, rA` | 取相反数 |
| `NOT` | `NOT rD, rA` | 按位取反（`~rA`） |

例子（寄存器 `r0..r9` 都在默认 16 个寄存器范围内）：

```asm
MOVI r0, 10
MOVI r1, 3
ADD r2, r0, r1      ; 13
SUB r3, r0, r1      ; 7
MUL r4, r0, r1      ; 30
DIV r5, r0, r1      ; 3   （10 / 3 向零截断）
MOD r6, r0, r1      ; 1   （10 % 3）
NEG r7, r1          ; -3
NOT r8, r0          ; -11 （按位取反：~10）
XOR r9, r0, r1      ; 9   （1010 xor 0011 = 1001）
HALT
```

在 Larkin 里执行后读寄存器就能验证，比如 `vas::reg_read(5)` 是 3，`vas::reg_read(8)` 是 -11。

几个容易踩的点：

* `DIV` / `MOD` 除数是 0 时不会让 Larkin 崩，而是抛一个可捕获的 `VASM202`。
* 负数除法：`-7 / 2` 是 `-3`（向零截断），`-7 % 2` 是 `-1`（符号跟被除数）。
* 所有源操作数都会**先读**再写目的寄存器，所以 `ADD r0, r0, r1` 这种写法完全没问题。
* 写寄存器用 `vas::reg_write(下标, 值)`，读用 `vas::reg_read(下标)`；下标从 0 开始。

---

## 4. 分支与循环：CMP + 跳转 + 标签

VirtualASM 没有 `if` 语句，也没有高级语言那种“真/假”布尔寄存器。条件跳转靠的是 `CMP` 设置的**比较标志 `cmp_flag`**：

* `CMP rA, rB` 做有符号比较，把 `cmp_flag` 设为：
  * `-1` 当 `rA < rB`
  * `0` 当 `rA == rB`
  * `1` 当 `rA > rB`
* 接下来的条件跳转看 `cmp_flag`：

| 指令 | 什么时候跳 |
|---|---|
| `JMP label` | 无条件跳 |
| `JZ label` / `JEQ label` | `cmp_flag == 0`（相等） |
| `JNZ label` | `cmp_flag != 0`（不等） |
| `JGT label` | `cmp_flag > 0`（前一个 `CMP` 的 `rA > rB`） |
| `JLT label` | `cmp_flag < 0`（前一个 `CMP` 的 `rA < rB`） |

> 关键习惯：**条件跳转必须紧跟在它要用的 `CMP` 后面**（中间别插别的 `CMP`）。
> 没有 `CMP` 时 `cmp_flag` 保持上一次的值；程序刚启动时它是 `0`（等于）。

### 4.1 循环：求 1 到 10 的和

```asm
MOVI r0, 0          ; sum = 0
MOVI r1, 1          ; i = 1
MOVI r2, 11         ; 上限（开区间：i 到 10 为止）
loop:
CMP r2, r1          ; 比较 11 和 i
JGT body            ; 11 > i 吗？是就继续循环
JMP done            ; 否则退出循环
body:
ADD r0, r0, r1      ; sum += i
MOVI r3, 1
ADD r1, r1, r3      ; i += 1
JMP loop            ; 回到条件判断
done:
HALT
```

执行完 `vas::reg_read(0)` 得到 55。

读这段代码的小技巧：

1. 先把“条件判断”写在 `loop:` 里：`CMP r2, r1` 把“上限”放左边、“当前值”放右边；`JGT body` 表示“只要上限还大于当前值就继续”。
2. `JMP loop` 无条件回到判断处。
3. 循环退出的条件是 `cmp_flag == 0`（`i` 到了 11），于是 `JGT` 不跳，顺着执行 `JMP done`。
4. 标签只影响跳转目标，不占指令下标；`loop:` 的地址就是 `CMP` 那条指令的下标（这里是 3）。

> 为什么不用 `JLT`？因为 `CMP r2, r1` 的左边是 11、右边是 i，`JGT` 更直观。
> 也可以写成 `CMP r1, r2; JLT body`，两种都对，只要左右和跳转条件配套即可。

### 4.2 条件跳转小练习

想判断 `a > b` 做不同的事，可以这样写：

```asm
MOVI r0, 3
MOVI r1, 5
CMP r0, r1          ; 3 和 5 比：cmp_flag = -1
JLT less            ; 若 a < b 跳 less
MOVI r2, 0          ; 否则 r2 = 0（a >= b）
JMP after
less:
MOVI r2, 1          ; a < b：r2 = 1
after:
HALT
```

这里 `vas::reg_read(2)` 是 1。注意 `JMP after` 不能省，否则会“掉进” `less` 分支。

---

## 5. 栈、PUSH / POP 与 CALL / RET

### 5.1 栈怎么长

SP 是一个内存地址，初始是 `memory_size`（默认 65536）。栈从高地址往低地址长：

```text
PUSH rS:   sp = sp - 1
           mem[sp] = rS
POP  rD:   rD = mem[sp]
           sp = sp + 1
```

* `PUSH` 时 `sp` 小于 0 就栈溢出 → `VASM201`。
* `POP` 时 `sp` 大于等于 `memory_size` 就栈下溢 → `VASM201`。
* 栈和普通内存、向量表共用同一片 65536 个字，**不会自动隔离**。默认从顶部往下长；如果栈用得深，会一路压到高地址的数据区，甚至压到向量表（`0x100..0x1FF`）。简单的 FakeOS 引导程序栈很浅，用默认 SP 就行；如果栈比较深，可以在启动时 `SET_SP 0x100`（把栈放到向量表下面、向低地址长），但要自己保证压栈/弹栈平衡（此时 `POP` 越过初始 SP 不会自动报错）。总之：**自己规划内存布局，别让栈撞上你的数据或向量表**。

小例子：

```asm
MOVI r0, 42
PUSH r0             ; 栈里压入 42
MOVI r1, 100
PUSH r1             ; 再压入 100
POP r2              ; r2 = 100（后进先出）
POP r3              ; r3 = 42
HALT
```

结果：`r2=100`，`r3=42`，栈又恢复原样。

### 5.2 CALL / RET：函数调用

* `CALL label`：把**下一条指令的下标**压栈（作为返回地址），然后跳到 `label`。
* `RET`：从栈顶弹出返回地址放回 PC。

```asm
MOVI r0, 5
CALL double         ; 调用 double，返回后继续执行下一行
HALT                ; 返回地址指向这里（下标 2）
double:
ADD r0, r0, r0      ; 5 -> 10
RET                 ; 回到 CALL 后面的 HALT
```

执行到 `HALT` 后 `r0=10`。`CALL` / `RET` 和 `PUSH` / `POP` 用的是**同一个栈**，所以函数里用 `PUSH`/`POP` 时要成对，返回前栈顶必须是 `CALL` 压进去的返回地址。嵌套调用也没问题，返回地址会一层层压栈、一层层弹出。

> 栈和调用栈共用：如果函数里 `PUSH` 一个值忘了 `POP`，`RET` 就会把那个值当返回地址，然后 PC 飞到奇怪的地方（通常报 `VASM205`）。调试时先数一数 `PUSH`/`POP` 是否配对。

---

## 6. 内存读写：LOAD / STORE

VirtualASM 没有“直接用立即数当地址”的 `LOAD r0, 0x20` 这种写法，内存访问**只支持寄存器间接寻址**：

```text
MOVI r1, 0x20       ; 地址先放进寄存器
STORE [r1], r0      ; mem[0x20] = r0
LOAD r2, [r1]       ; r2 = mem[0x20]
```

* `LOAD rD, [rA]`：读 `mem[rA]` 到 `rD`。
* `STORE [rA], rS`：把 `rS` 写到 `mem[rA]`。
* 地址必须在 `0..memory_size-1`（默认 `0..65535`），越界报 `VASM203`。
* 记住地址是**字地址**：`mem[1]` 是第二个字，不是第二个字节。

综合小例子——把 42 存到 `0x20`，读出来，再走一遍栈：

```asm
MOVI r0, 42
MOVI r1, 0x20
STORE [r1], r0      ; mem[0x20] = 42
LOAD r2, [r1]       ; r2 = 42
PUSH r0             ; 压入 42
MOVI r3, 100
PUSH r3             ; 再压入 100
POP r4              ; r4 = 100
POP r5              ; r5 = 42
MOVI r6, 42
ADD r7, r2, r6      ; r7 = 42 + 42 = 84
HALT
```

结果：`r2=42`、`r4=100`、`r5=42`、`r7=84`，`vas::mem_read(0x20)` 也是 42。

> `vas::mem_read(地址)` / `vas::mem_write(地址, 值)` 可以在 Larkin 里直接读写这片内存，调试或给内核传“信箱”数据时很好用。

---

## 7. 特权与中断

FakeOS 里内核是要管事的：用户程序不能随便改栈指针、不能直接停机。VirtualASM 用**特权模式**和**中断**来模拟这件事。

### 7.1 谁需要特权

下面这些指令是**特权指令**，只有 `privileged == true` 时才能执行：

`SET_SP`、`SET_PC`、`PRIV_ON`、`PRIV_OFF`、`CALL_LK`、`IRET`、`EI`、`DI`、`HALT`。

普通指令（算术、比较、跳转、`LOAD`/`STORE`、`PUSH`/`POP`、`CALL`/`RET`、`INT`、`GET_SP`、`GET_PC` 等）在用户态也能执行。

* 启动时默认是**特权态**（内核/引导程序）；想进入用户态，执行 `PRIV_OFF`。
* 想回到特权态，可以执行 `PRIV_ON`（但这本身是特权指令，用户态不能随便用）。
* 用户态执行特权指令时：
  * 如果**特权陷阱向量**（默认向量 `13`）在向量表里**有**登记的处理程序，就按陷阱处理（详见 7.3），**不会**让 VM 报错；
  * 如果**没有**登记处理程序，就报错 `VASM210`（`line N: privilege violation: <指令> requires privileged mode`）。

最简单的例子——用户态停机且没装陷阱处理程序：

```larkin
import vas

fn main() -> Void {
    try {
        let result = vas::exec("PRIV_OFF\nHALT\n")
        println("unexpected halted=" + str(result.halted))
    } except CustomError(E, "VASM210") as err {
        println(str(err.code) + ": " + err.message)
    }
}
```

输出形如 `VASM210: line 2: ...`（`err.message` 总是以 `line 2: ` 开头，后面是具体说明）。

### 7.2 向量表：中断处理程序放哪儿

* 向量表从 `vector_table_base` 开始，默认 `0x100`（十进制 256），共 **256 个表项**，占 `0x100..0x1FF`。
* 表项 `mem[0x100 + 向量号]` 存放处理程序的**指令地址**（`0..size-1`）；`0` 表示“未登记”。
* 向量号范围 `0..255`。
* 登记方式：
  * 用 Larkin API：`vas::set_interrupt_handler(向量号, 地址)`（地址 `0` 表示注销）；
  * 或者在汇编里用 `STORE` 直接写表项（用 `GET_PC` + 偏移算出标签地址，见 7.4 的例子）。

### 7.3 中断怎么进、怎么出

**进入中断**时，硬件（模拟器）会做这些事：

1. 把返回地址压栈：**软件中断 `INT` 压的是下一条指令的地址；外部中断压的是当前被打断的指令地址**（下面细说）。
2. 再把一个 `flags` 字压栈：`flags` 的 bit0 是进入前的特权位，bit1 是进入前的 `IF`。也就是 `flags = 旧特权 + 2 * 旧IF`。
3. `pc = 处理程序地址`，`privileged = true`，`IF = false`（处理程序默认关外部中断，避免一进来又被外部中断打断）。

**`IRET`**（特权指令）负责返回：

1. 先弹出 `flags`，再弹出 `pc`（栈下溢报 `VASM201`）；
2. 恢复 `privileged = flags & 1`，`IF = (flags >> 1) & 1`；
3. 跳到弹出的 `pc` 继续执行。

两种中断来源：

* **软件中断 `INT 向量号`**（任何模式都能用）：
  * 立即进入处理程序，不受 `IF` 影响；向量范围 `0..255`（非法操作数在汇编时就是 `VASM103`）；
  * 如果该向量没有登记处理程序 → `VASM207`；
  * 返回地址 = `INT` 的下一条指令。
* **外部中断 `vas::inject_interrupt(向量号)`**：
  * 把中断放进一个 FIFO 队列（容量 256，满了报 `VASM212`）；向量号必须在 `0..255`，否则调用时就是 `VASM207`；
  * 只有当 `IF == true` 且队列非空时，才会在**下一条指令执行之前**投递：弹出队首，压入**当前 pc**，再压 `flags`，`pc = 处理程序`，`privileged = true`，`IF = false`；
  * 投递本身**不增加步数**；`vas::step()` 如果遇到待投递的中断，只完成投递就立刻返回（不执行指令）；`vas::resume()` 也会在指令边界投递；
  * 返回地址是“被打断的那条指令”，所以 `IRET` 后会继续执行它（和软件中断不同）；
  * 如果该向量没有登记处理程序 → `VASM207`。
* `EI` / `DI`（特权指令）：打开 / 关闭 `IF`。`vas::inject_interrupt` 在 `IF=false` 时仍然可以入队，只是等你 `EI` 之后、下一条指令边界才投递。

### 7.4 完整例子：软件中断 + 自登记向量

下面这段程序用 `GET_PC` 算出标签 `handler` 的指令地址，写进向量 1 的表项（`0x100 + 1 = 0x101`），然后 `EI` 打开中断、`INT 1` 触发软件中断，处理程序把 `r3` 设为 42 后 `IRET` 返回，最后 `HALT` 停机。

```asm
; 第 0 条往后的下标都标在左边注释里，方便数
SET_SP 65536           ; [0]  栈顶 = 65536
PRIV_ON                ; [1]  确保特权态
MOVI r1, 0x101         ; [2]  向量 1 的表项地址 = 0x100 + 1
GET_PC r0              ; [3]  r0 = 下一条指令的下标 = 4
MOVI r2, 6             ; [4]  处理程序在 4 + 6 = 10
ADD r0, r0, r2         ; [5]  r0 = 10（处理程序地址）
STORE [r1], r0         ; [6]  mem[0x101] = 10
EI                     ; [7]  IF = true
INT 1                  ; [8]  软件中断：压入 9、flags；跳到 10；特权=1，IF=0
HALT                   ; [9]  处理程序 IRET 后回到这里停机
handler:
MOVI r3, 42            ; [10] 处理程序（在此为特权态）
IRET                   ; [11] 弹出 flags 与 pc，恢复到 9 并继续
```

在 Larkin 里运行：

```larkin
import vas

fn main() -> Void {
    let source = "SET_SP 65536\nPRIV_ON\nMOVI r1, 0x101\nGET_PC r0\nMOVI r2, 6\nADD r0, r0, r2\nSTORE [r1], r0\nEI\nINT 1\nHALT\nhandler:\nMOVI r3, 42\nIRET\n"
    let result = vas::exec(source)
    println("halted=" + str(result.halted) + " steps=" + str(result.steps) + " pc=" + str(result.pc))
    println("r3=" + str(vas::reg_read(3)))
    println("vector1=" + str(vas::mem_read(0x101)))
}
```

预期输出：

```text
halted=true steps=12 pc=10
r3=42
vector1=10
```

逐步理解：

1. `GET_PC r0` 取得的是“下一条指令”的下标 4（PC 在执行当前指令前已经指向下一条）；再加偏移 6，得到处理程序所在的下标 10。
2. `STORE [r1], r0` 把 10 写进 `mem[0x101]`，也就是向量 1 的处理程序地址。
3. `INT 1` 进入处理程序：压入返回地址 9，再压 `flags`（进入前特权=1、IF=1，所以 `flags = 1 + 2 = 3`）；跳进 `handler`，此时特权=1、IF=0。
4. 处理程序执行 `MOVI r3, 42`，`IRET` 弹出 `flags=3` 和 `pc=9`，恢复特权=1、IF=1，跳到 `HALT`。
5. `HALT` 停机，`pc` 指向它后面的下标 10；`steps` 一共 12 步（`HALT` 算一步）。
6. `vector1=10` 说明表项确实写进去了。

> 数下标时别忘了：**标签不占下标**，只有指令才占。`handler:` 这一行只是给下标 10 起名字。
> 如果你把处理程序放在 `INT` 的下一条，`IRET` 会回到处理程序自己，变成死循环——给处理程序选个不挡路的位置。

### 7.5 特权陷阱（向量 13）

特权陷阱和中断几乎一样，只是触发原因是“用户态执行了特权指令”：

* 默认陷阱向量是 `13`（表项 `mem[0x100 + 13] = mem[0x10D]`）。
* 触发时：压入**下一条指令**的地址，再压 `flags`，`pc = 处理程序`，`privileged = true`，`IF = false`。那条违规的特权指令**不会被执行，也不计入步数**（和外部中断投递一样）。
* 因为返回地址是下一条指令，所以处理程序最后 `IRET` 的话**不会重试**那条违规指令，而是从下一条继续。
* 如果向量 13 没有登记处理程序：直接报 `VASM210`。

下面装好向量 13 的陷阱处理程序，再在用户态执行 `SET_SP`（特权指令）。处理程序在特权态运行，直接 `HALT` 停机：

```asm
; 装向量 13 的特权陷阱，然后从用户态触发它
SET_SP 0x100           ; [0]  栈放在向量表下方，避免栈压到向量表
PRIV_ON                ; [1]
MOVI r1, 0x10D         ; [2]  0x100 + 13（默认陷阱向量）
GET_PC r0              ; [3]  r0 = 4
MOVI r2, 6             ; [4]  处理程序在 4 + 6 = 10
ADD r0, r0, r2         ; [5]  r0 = 10
STORE [r1], r0         ; [6]  登记处理程序
PRIV_OFF               ; [7]  进入用户态
SET_SP 0x100           ; [8]  用户态执行特权指令 -> 陷阱（不报 VASM210）
MOVI r6, 1             ; [9]  陷阱的返回地址（本演示里不会被走到）
handler:
MOVI r5, 99            ; [10] 处理程序（进入时已经是特权态）
HALT                   ; [11] 特权 HALT 直接停机
```

在 Larkin 里运行并读 `r5`、`r6`：

```larkin
import vas

fn main() -> Void {
    let source = "SET_SP 0x100\nPRIV_ON\nMOVI r1, 0x10D\nGET_PC r0\nMOVI r2, 6\nADD r0, r0, r2\nSTORE [r1], r0\nPRIV_OFF\nSET_SP 0x100\nMOVI r6, 1\nhandler:\nMOVI r5, 99\nHALT\n"
    let result = vas::exec(source)
    println("halted=" + str(result.halted))
    println("r5=" + str(vas::reg_read(5)) + " r6=" + str(vas::reg_read(6)))
}
```

输出：

```text
halted=true
r5=99 r6=0
```

`r5=99` 说明陷阱处理程序跑了；`r6=0` 说明下一条指令（下标 9）没被执行（处理程序直接 `HALT` 了）。如果真实内核想让违规的任务继续，可以在处理程序末尾 `IRET`：它会回到下标 9 的用户态指令继续执行（**不会**重试下标 8 的 `SET_SP`）。注意处理程序若 `IRET` 回用户态，之后用户态再也没有 `HALT` 权限，通常要由内核通过 `CALL_LK` 或别的协议来收尾。

> 小提示：用 `SET_SP 0x100` 把栈放在向量表下方时，栈只有 256 个字（地址 0..255）可用，对引导程序和小内核足够；要更大空间也可以把数据/栈放到别处，只要避开向量表 `0x100..0x1FF` 并保持压栈弹栈平衡。

---

## 8. CALL_LK：从汇编调用 Larkin 内核

这才是 FakeOS 的关键：**引导程序用 VirtualASM 写，内核用 Larkin 写**，两边通过 `CALL_LK` 连接。

### 8.1 规则

* 先用 `vas::export("名字", larkin函数)` 把 Larkin 函数登记成符号。
* 汇编里写 `CALL_LK 名字`（**特权指令**）：同步调用那个 Larkin 函数，不带参数。
* 如果 Larkin 函数返回 `Int`，这个返回值会被写进 `r0`；返回 `Void` 或其他类型时 `r0` 保持不变。
* 找不到符号或者回调失败 → 报 `VASM211`。
* 回调是同步执行的：`CALL_LK` 这一条指令要等 Larkin 函数返回后才继续执行下一条汇编。
* 在 Larkin 回调里可以调用 `vas::` 的其他接口：`vas::halt()` 会立刻停止当前正在跑的 VirtualASM 实例；`vas::reg_read` / `vas::mem_read` 可以读汇编传过来的参数。
* 反过来，Larkin 里也可以直接用 `vas::call_larkin("名字")` 调已登记的符号（不经过汇编）。

### 8.2 参数怎么传

因为 `CALL_LK` 不带参数，引导程序可以把参数放在**寄存器**或**内存信箱**里：

* 寄存器：汇编 `MOVI r0, 7` 后 `CALL_LK kernel_main`；内核里 `vas::reg_read(0)` 就是 7（前提：`kernel_main` 返回 `Void`，不会覆盖 `r0`）。
* 内存：汇编 `MOVI r1, 0x20; MOVI r2, 123; STORE [r1], r2`，内核里 `vas::mem_read(0x20)` 就是 123。

### 8.3 一个完整的 FakeOS 启动例子

`boot.vas`（引导程序）：

```asm
; 把参数准备好，然后交给 Larkin 内核
MOVI r0, 7             ; 寄存器参数：r0 = 7
MOVI r1, 0x20
MOVI r2, 123
STORE [r1], r2         ; 内存信箱：mem[0x20] = 123
SET_SP 0x100           ; 栈放在向量表下方（避开 0x100..0x1FF）
PRIV_ON                ; 确保特权态
CALL_LK kernel_main    ; 调 Larkin 内核（同步）
HALT                   ; 内核返回后停机
```

`kernel.lk`（Larkin 内核 + 宿主机；也可以拆成两个文件）：

```larkin
import vas

export fn kernel_main() -> Void {
    let arg = vas::reg_read(0)
    let mail = vas::mem_read(0x20)
    println("FakeOS kernel: boot arg=" + str(arg) + ", mailbox=" + str(mail))
    vas::halt()            // 也可以不调：返回后 boot 的 HALT 会停机
}

fn main() -> Void {
    vas::export("kernel_main", kernel_main)
    let boot = "MOVI r0, 7\nMOVI r1, 0x20\nMOVI r2, 123\nSTORE [r1], r2\nSET_SP 0x100\nPRIV_ON\nCALL_LK kernel_main\nHALT\n"
    let result = vas::exec(boot)
    println("halted=" + str(result.halted))
}
```

输出：

```text
FakeOS kernel: boot arg=7, mailbox=123
halted=true
```

流程：

1. 宿主机把 `kernel_main` 登记为 `"kernel_main"` 符号，然后 `vas::exec(boot)` 汇编并启动引导程序。
2. `boot.vas` 把参数放进 `r0` 和 `mem[0x20]`，设好栈和特权态。
3. `CALL_LK kernel_main` 进入 Larkin 内核；内核通过 `vas::reg_read(0)` 与 `vas::mem_read(0x20)` 读取参数，并用 `println` 输出（这是汇编做不到的事）。
4. 内核调用 `vas::halt()` 立刻停机；`exec` 返回 `StepResult(halted=true, ...)`。
5. 如果内核不调用 `vas::halt()` 而是正常返回，`CALL_LK` 之后的 `HALT` 会停机（`r0` 保持 7 不变）。如果 `kernel_main` 返回 `Int`，这个返回值会写入 `r0`。

> 仓库里的 `demo/run.py` 演示了同样的模式（Python 宿主用 `larkin.vas.VM` 直接注册内核回调，而不是在 Larkin 里 `vas::exec`）：可以对照阅读。
> 小内核通常不需要在普通构建里当入口：加一个空的 `fn main() -> Void {}`，这样 `larkin build` / `larkin check` 也能通过；真正的入口是导出给 `CALL_LK` 的 `kernel_main`。

---

## 9. 出错怎么办：VASM 错误码与捕获

### 9.1 统一约定

* 所有错误在 Python 里是 `VasError`，在 Larkin 里是可捕获的 `CustomError(E, 错误码, 消息)`。
* 错误码：`VASM1xx` 是汇编阶段错误，`VASM2xx` 是运行阶段错误。
* Python 的 `VasError` 有 `.code`（字符串）、`.line`（行号）、`.message`（**不含** `line N: ` 前缀的详细说明）；`str(err)` 总是 `line N: <详细说明>`，因此**总是以 `line N: ` 开头**。
* Larkin 里 `err.code` 是错误码字符串，`err.message` 是完整消息（同样以 `line N: ` 开头）。
* 没有对应指令的 API 错误（例如 `mem_read` 越界、向量非法等），`line N` 用当前/上一条指令的行号；还没执行过指令时用 `line 1: `。

### 9.2 错误码速查

**汇编错误（`assemble` / `vas::assemble` 抛出）：**

| 码 | 含义 |
|---|---|
| `VASM101` | 语法错误（行格式不对、缺逗号/括号、标签名不合法等） |
| `VASM102` | 未知助记符 |
| `VASM103` | 操作数不合法（个数不对、寄存器非法、立即数非法/越界、向量非法、操作数形式不对） |
| `VASM104` | 标签未定义 |
| `VASM105` | 标签重复定义 |

**运行错误（`run` / `resume` / `step` / `exec` 或 API 抛出）：**

| 码 | 含义 |
|---|---|
| `VASM201` | 栈溢出/下溢、非法 SP（`PUSH`/`POP`/`CALL`/`RET`/`IRET`、`SET_SP`） |
| `VASM202` | 除以 0 或对 0 取模 |
| `VASM203` | 非法内存访问（`LOAD`/`STORE` 越界，以及 `mem_read`/`mem_write` 越界） |
| `VASM204` | 超过步数上限（默认 1,000,000；`HALT` 本身也计步） |
| `VASM205` | 非法指令指针（跳转到末尾之外、`SET_PC` 越界、非法返回地址/处理程序地址、程序掉出末尾） |
| `VASM206` | 非法寄存器下标（寄存器 API 以及指令操作数超出实际寄存器数） |
| `VASM207` | 中断向量非法或未登记（`INT`、`inject_interrupt`、投递、登记处理程序） |
| `VASM208` | 保留 |
| `VASM209` | 没有加载程序 / VM 状态非法 |
| `VASM210` | 特权违规：用户态执行特权指令且特权陷阱向量没有处理程序 |
| `VASM211` | 未知的 Larkin 符号 / `CALL_LK` 回调失败 |
| `VASM212` | 外部中断队列溢出（容量 256） |

### 9.3 在 Larkin 里捕获

```larkin
import vas

fn main() -> Void {
    try {
        let bad = vas::assemble("MOVI r0, 1\nFROB\nHALT\n")
        println("ok size=" + str(bad.size))
    } except CustomError(E, "VASM102") as err {
        println(str(err.code) + ": " + err.message)
    }
}
```

输出形如：

```text
VASM102: line 2: ...
```

`err.message` 以 `line 2: ` 开头，后面是具体原因。再试几个：

```larkin
import vas

fn main() -> Void {
    // 运行时除零：VASM202
    try {
        let r = vas::exec("MOVI r0, 10\nMOVI r1, 0\nDIV r2, r0, r1\nHALT\n")
        println("ok halted=" + str(r.halted))
    } except CustomError(E, "VASM202") as err {
        println(str(err.code) + ": " + err.message)
    }
    // 标签未定义：VASM104
    try {
        let p = vas::assemble("JMP nowhere\nHALT\n")
        println("ok size=" + str(p.size))
    } except CustomError(E, "VASM104") as err {
        println(str(err.code) + ": " + err.message)
    }
    // 越界访存：VASM203
    try {
        let r = vas::exec("MOVI r0, 70000\nLOAD r1, [r0]\nHALT\n")
        println("ok halted=" + str(r.halted))
    } except CustomError(E, "VASM203") as err {
        println(str(err.code) + ": " + err.message)
    }
}
```

输出都是 `<错误码>: line N: ...` 的形式，`N` 指向出问题的那条指令（示例里分别是第 3、1、2 行）。

> 注意：`vas::exec` 同时包含“汇编”和“运行”两个阶段，所以它可能抛 `VASM1xx` 也可能抛 `VASM2xx`。
> 如果只想处理某一类，可以分别 `except`；也可以先用 `try { vas::assemble(...) }` 把汇编错误单独接住，再执行 `vas::run`。

在 Python 里：

```python
from larkin.vas import VasError, assemble

try:
    assemble("JMP nowhere\nHALT\n")
except VasError as err:
    print(err.code, err.line, str(err))   # VASM104 1 line 1: ...
```

---

## 10. 调试：单步、看寄存器和内存

不要一上来就 `exec` 一跑到底。VirtualASM 给了单步和读写寄存器的接口，像调试器一样用：

| 调用 | 作用 |
|---|---|
| `vas::assemble(source)` | 只汇编，拿到 `Program`（`size` 指令数、`ops` 助记符列表） |
| `vas::load(program)` | 加载并把状态重置到初始（PC=0、寄存器/内存清零、SP=memory_size、特权=初始值、IF=初值、cmp_flag=0、清空待处理中断；保留已导出的符号） |
| `vas::step()` | 执行一条指令（或投递一个待处理中断），返回当前 `StepResult`；停机后继续 `step` 只会返回停机状态 |
| `vas::resume()` | 从当前位置继续跑到 `HALT` |
| `vas::run(program)` | 加载并跑到 `HALT` |
| `vas::exec(source)` | 汇编 + 加载 + 跑到 `HALT` |
| `vas::runvasfile(path)` | 读取 `.vas` 文件 + 汇编 + 加载 + 跑到 `HALT` |
| `vas::reg_read(i)` / `vas::mem_read(addr)` | 读状态 |
| `vas::get_pc()` / `vas::get_sp()` / `vas::is_privileged()` | 看 PC、SP、特权位 |
| `result.halted` / `.pc` / `.steps` / `.privileged` / `.interrupts_enabled` | `StepResult` 快照 |

单步示例：

```larkin
import vas

fn main() -> Void {
    let program = vas::assemble("MOVI r0, 6\nMOVI r1, 7\nMUL r2, r0, r1\nHALT\n")
    println("instructions=" + str(program.size))
    vas::load(program)
    let mut state = vas::step()
    println("after 1: pc=" + str(state.pc) + " steps=" + str(state.steps) + " r0=" + str(vas::reg_read(0)))
    state = vas::step()
    state = vas::step()
    println("after 3: pc=" + str(state.pc) + " r2=" + str(vas::reg_read(2)))
    state = vas::step()
    println("after 4: halted=" + str(state.halted) + " steps=" + str(state.steps) + " pc=" + str(state.pc))
}
```

输出：

```text
instructions=4
after 1: pc=1 steps=1 r0=6
after 3: pc=3 r2=42
after 4: halted=true steps=4 pc=4
```

注意 `pc` 是“下一条要执行的指令”的下标：执行完 `MOVI r0, 6`（下标 0）后 `pc=1`；执行完 `HALT`（下标 3）后 `pc=4`（下标 3 的下一条）。

调试小贴士：

* 先 `vas::disassemble(program)` 把程序还原成规范文本对照下标（`Program.ops` 也能直接看助记符列表）。
* 大循环里 `exec` 卡住时，多半是死循环（步数上限 `VASM204` 报错）或条件跳转写反了；用 `load` + 循环 `step()` 在关键位置打印 `pc` 和寄存器。
* 外部中断在 `IF=true` 时会在指令边界被投递：`step()` 遇到待投递中断只投递、不执行指令，`steps` 不增加——看到 `steps` 没变但 `pc` 跳到处理程序，是正常现象。
* 想在停机前看状态，就在 `HALT` 之前用 `vas::reg_read` / `vas::mem_read` 读（在 Larkin 宿主里，等 `exec`/`run` 返回后再读也完全可以，寄存器/内存会保留）。
* 没有加载程序就调用 `step`/`resume`/`run` 之类，会得到 `VASM209`；先 `vas::load(program)` 或直接 `vas::exec(source)`。

---

## 11. 完整迷你引导程序实战

把前面的东西拼起来，做一个“有参数、有输出、有陷阱处理”的小 FakeOS 启动流程。

### 11.1 目标

1. 引导程序（`boot.vas`）用 VirtualASM 写：
   * 把两个参数交给内核：`r0 = 7`，`mem[0x20] = 123`；
   * 安装软件中断 1 的处理程序（向量 1），并用 `INT 1` 触发它确认能正常返回；
   * 设置栈、进入特权态；
   * `CALL_LK kernel_main` 调 Larkin 内核；
   * 最后 `HALT`。
2. 内核（`kernel.lk`）用 Larkin 写：
   * 读取 `r0`、`mem[0x20]` 和中断处理程序留下的 `r5`，打印一行；
   * 由宿主 `vas::export("kernel_main", kernel_main)` 登记内核符号，再 `vas::exec(boot)` 启动引导程序，打印最终状态。

为了简单，这个例子里把 `boot` 放在宿主的 `main` 里（真实项目可以把 `boot.vas` 放一个 `.vas` 文件，用 `std::io` 读进来，或直接作为字符串常量）。

### 11.2 引导程序 `boot.vas`（带中断处理）

引导程序要做的事：

1. 把两个参数交给内核：`r0 = 7`，`mem[0x20] = 123`；
2. 安装软件中断 1 的处理程序（向量 1 的表项在 `0x100 + 1 = 0x101`）；
3. 设置栈（放在向量表下方 `0x100`）、进入特权态、打开中断；
4. 用 `INT 1` 触发一次软件中断，验证处理程序能跑、能返回；
5. `CALL_LK kernel_main` 调 Larkin 内核，最后 `HALT` 停机。

先把指令一条条数出来（**标签不占下标**，只有指令才占）：

| 下标 | 指令 | 说明 |
|---|---|---|
| 0 | `MOVI r0, 7` | 寄存器参数 |
| 1 | `MOVI r1, 0x20` | 内存信箱地址 |
| 2 | `MOVI r2, 123` | 信箱内容 |
| 3 | `STORE [r1], r2` | `mem[0x20] = 123` |
| 4 | `SET_SP 0x100` | 栈放在向量表下方 |
| 5 | `PRIV_ON` | 确保特权态 |
| 6 | `MOVI r1, 0x101` | 向量 1 的表项地址 |
| 7 | `GET_PC r3` | `r3 = 8`（下一条指令的下标） |
| 8 | `MOVI r4, 7` | 处理程序偏移：`8 + 7 = 15` |
| 9 | `ADD r3, r3, r4` | `r3 = 15`（处理程序地址） |
| 10 | `STORE [r1], r3` | `mem[0x101] = 15` |
| 11 | `EI` | `IF = true` |
| 12 | `INT 1` | 软件中断：压入 13、flags；跳到 15；特权=1，IF=0 |
| 13 | `CALL_LK kernel_main` | `IRET` 后回到这里；恢复进入 `INT 1` 前的特权/IF |
| 14 | `HALT` | 内核返回后停机 |
| 15 | `MOVI r5, 42` | 中断 1 处理程序 |
| 16 | `IRET` | 弹出 flags 与 pc，回到下标 13 |

对应源码：

```asm
; boot.vas -- FakeOS 迷你引导程序
MOVI r0, 7             ; [0]  寄存器参数
MOVI r1, 0x20          ; [1]
MOVI r2, 123           ; [2]
STORE [r1], r2         ; [3]  mem[0x20] = 123
SET_SP 0x100           ; [4]  栈在向量表下方
PRIV_ON                ; [5]
MOVI r1, 0x101         ; [6]  向量 1 表项 = 0x100 + 1
GET_PC r3              ; [7]  r3 = 8
MOVI r4, 7             ; [8]  处理程序在 8 + 7 = 15
ADD r3, r3, r4         ; [9]  r3 = 15
STORE [r1], r3         ; [10] mem[0x101] = 15
EI                     ; [11]
INT 1                  ; [12] 触发软件中断 1 -> 处理程序
CALL_LK kernel_main    ; [13] 中断返回后调内核
HALT                   ; [14] 内核返回后停机
int1_handler:
MOVI r5, 42            ; [15] 中断 1 处理程序：r5 = 42
IRET                   ; [16] 回到下标 13
```

关键点：

* 处理程序在下标 15；`GET_PC` 在下标 7 处读到的是 8，所以偏移是 `15 - 8 = 7`。
* 软件中断的返回地址是 `INT 1` 的下一条（下标 13），所以 `IRET` 后继续执行 `CALL_LK kernel_main`，然后 `HALT`。
* 进入处理程序时 `IF` 被自动清零、特权=1；`IRET` 把进入前的特权（1）和 `IF`（1）恢复回来，所以回到下标 13 后仍然可以执行特权的 `CALL_LK` 和 `HALT`。

### 11.3 内核 `kernel.lk`

内核只负责读参数、打印和返回（不要在内核里重新 `exec` 新程序——那会重置当前实例，把引导程序装好的向量表和寄存器都清掉）：

```larkin
import vas

export fn kernel_main() -> Void {
    let arg = vas::reg_read(0)          // 7
    let mail = vas::mem_read(0x20)      // 123
    let irq = vas::reg_read(5)          // 42：中断处理程序设的
    println("FakeOS kernel: arg=" + str(arg) + ", mail=" + str(mail) + ", irq=" + str(irq))
}

fn main() -> Void {
    vas::export("kernel_main", kernel_main)
    let boot = "MOVI r0, 7\nMOVI r1, 0x20\nMOVI r2, 123\nSTORE [r1], r2\nSET_SP 0x100\nPRIV_ON\nMOVI r1, 0x101\nGET_PC r3\nMOVI r4, 7\nADD r3, r3, r4\nSTORE [r1], r3\nEI\nINT 1\nCALL_LK kernel_main\nHALT\nint1_handler:\nMOVI r5, 42\nIRET\n"
    let result = vas::exec(boot)
    println("halted=" + str(result.halted) + " steps=" + str(result.steps))
}
```

预期输出：

```text
FakeOS kernel: arg=7, mail=123, irq=42
halted=true steps=17
```

步数是这样数出来的：下标 0..12 共 13 条指令（`INT 1` 是第 13 条），处理程序 `MOVI r5, 42`（第 14 条）和 `IRET`（第 15 条）后回到 13，再执行 `CALL_LK kernel_main`（第 16 条；回调里的 Larkin 代码不算 VirtualASM 指令步数）和 `HALT`（第 17 条），所以 `steps=17`。注意 `HALT` 本身计一步；`pc` 最后停在 15（`HALT` 位于下标 14，执行后 PC 已指向下一条）。

> 调试时不必背数字：打印 `str(result.steps)`、`result.pc` 和寄存器值现场核对即可。
> 如果内核返回 `Int`，该值会写进 `r0`；这里 `kernel_main` 返回 `Void`，所以 `r0` 保持引导程序设的 7。如果内核里调用 `vas::halt()`，VM 会立刻停机（后面的 `HALT` 不再执行），`exec` 同样返回 `halted=true`。

### 11.4 拆成文件（真实项目）

真实项目里可以把引导程序单独放 `boot.vas`，在 Larkin 里用 `std::io::read_file("boot.vas")` 读入（需要 `std` 标准库），再 `vas::exec(boot)`；更省事的写法是 `vas::runvasfile("boot.vas")`，它内部就是 `vas::exec(io::read_file(path))`，名称是 "run vas file" 的连写缩写。内核可以单独放 `kernel.lk`，由 `larkin` 编译后通过 Python `larkin.vas.VM.export("kernel_main", ...)` 注册（仓库的 `demo/run.py` 就是这种形式）。两种方式（Larkin 宿主 / Python 宿主）内核写法完全一样：导出一个 `kernel_main`，通过 `vas::reg_read` / `vas::mem_read` 读引导程序留下的参数与状态，用 `println` 输出，最后 `vas::halt()` 或正常返回。

---

## 12. 常见坑与检查清单

* **PC / 标签地址是指令下标，不是内存地址**：`JMP` 目标、`INT` 表项、`GET_PC` 读到的都是“第几条指令”。数字下标时记得标签行不占下标。
* **`CMP` 的左右**：`CMP rA, rB` 置 `cmp_flag = 比较(rA, rB)`；`JGT` 表示 `rA > rB`，`JLT` 表示 `rA < rB`。条件跳转要紧跟 `CMP`。
* **`HALT`、`SET_SP`、`SET_PC`、`PRIV_ON/OFF`、`CALL_LK`、`EI/DI`、`IRET` 都是特权指令**：用户态执行它们会触发特权陷阱（有处理程序）或 `VASM210`（没有）。
* **栈和内存是一家人**：SP 初值是 `memory_size`（65536），`PUSH` 先减 1；`CALL`/`RET`/`INT`/`IRET` 都用同一个栈；栈太深会撞数据或向量表 `0x100..0x1FF`。规划好布局；用 `SET_SP 0x100` 时自己保证压栈弹栈平衡。
* **程序必须走到 `HALT`**：跳转越界、`SET_PC` 越界、执行掉出末尾都会 `VASM205`。
* **`INT` 的返回地址是下一条指令；外部中断的返回地址是当前指令**。前者 `IRET` 后不重试 `INT`，后者 `IRET` 后继续执行被打断的指令。
* **`flags` 编码**：`bit0 = 进入前的特权位`，`bit1 = 进入前的 IF`；`IRET` 按 `privileged = flags & 1`、`IF = (flags >> 1) & 1` 恢复。
* **`INT` 不受 `IF` 影响；外部中断只有 `IF=true` 才在指令边界投递**（`EI` 之后）；`vas::inject_interrupt` 队列满 256 → `VASM212`。
* **`CALL_LK` 不传参数**：参数放寄存器/内存；`Int` 返回值写 `r0`，`Void`/其他类型不改 `r0`；找不到符号 → `VASM211`；回调里 `vas::halt()` 会停掉当前实例。
* **`vas::load` 会重置状态**（寄存器/内存清零、SP 复位、清空中断队列），但保留已 `export` 的符号；不要在想要保留向量表/寄存器时随手 `exec`/`run` 新程序。
* **没有 `PRINT`/输入指令**：输出走 `CALL_LK` 或宿主读寄存器/内存。
* **`VASMxxx` 消息总以 `line N: ` 开头**：Larkin 里用 `err.code` / `err.message`，Python 里用 `err.code` / `err.line` / `err.message`。
* **不是沙箱**：VirtualASM 只是模拟器，不提供隔离保证；别执行不受信任的汇编。

---

## 13. 速查表

### 13.1 指令

```text
数据：  MOVI rD, imm | MOV rD, rS | ADD/SUB/MUL/DIV/MOD/AND/OR/XOR rD, rA, rB | NEG/NOT rD, rA
比较：  CMP rA, rB
跳转：  JMP/JZ/JEQ/JNZ/JGT/JLT label
内存：  LOAD rD, [rA] | STORE [rA], rS
栈：    PUSH rS | POP rD | CALL label | RET
系统：  SET_SP imm* | GET_SP rD | SET_PC imm* | GET_PC rD | PRIV_ON* | PRIV_OFF*
        CALL_LK name* | INT vector | IRET* | EI* | DI* | HALT(HLT)* | NOP
```

带 `*` 的是特权指令（`INT`、`GET_SP`、`GET_PC` 不是）。

### 13.2 向量表与默认值

* 内存：65536 字（`0..65535`），每字 64 位有符号、回绕；寄存器 `r0..r15`；步数上限 1,000,000。
* 向量表：`0x100..0x1FF`（256 项）；`mem[0x100 + 向量号]` = 处理程序指令地址，`0` 未登记；默认特权陷阱向量 `13`；外部中断队列容量 256。
* 中断帧：压 `return_pc`，再压 `flags`（`bit0=旧特权`，`bit1=旧IF`）；进入后特权=1、IF=0；`IRET` 先弹 `flags` 再弹 `pc`。

### 13.3 Larkin 接口

```larkin
import vas

vas::assemble(text) -> Program        // Program.size / Program.ops
vas::disassemble(program) -> Str
vas::load(program) / vas::run(program) -> StepResult / vas::exec(source) -> StepResult
vas::step() -> StepResult / vas::resume() -> StepResult
vas::export(name, fn) / vas::call_larkin(name) -> Int
vas::inject_interrupt(vector) / vas::set_interrupt_handler(vector, address)
vas::set_sp/get_sp/set_pc/get_pc/set_privileged/is_privileged/halt
vas::mem_read/mem_write/reg_read/reg_write
vas::configure(memory_size, register_count, step_limit)
vas::memory_size() / vas::register_count() / vas::step_limit()
```

* `StepResult`：`halted, pc, steps, privileged, interrupts_enabled`。
* 错误：`try { ... } except CustomError(E, "VASM202") as err { println(str(err.code) + ": " + err.message) }`。

### 13.4 Python 接口（`larkin.vas`）

```python
from larkin.vas import VM, VasError, assemble, disassemble, execute

vm = VM(memory_size=65536, register_count=16, step_limit=1_000_000)
vm.export("kernel_main", callback)
program = assemble("MOVI r0, 6\nHALT\n")
result = vm.run(program)        # or: vm.load(program); vm.step(); vm.resume()
print(result.halted, result.pc, result.steps, vm.reg_read(0), vm.mem_read(0x20))
```

* 出错抛 `VasError`：`.code` / `.line` / `.message`（`.message` 是不带前缀的详情）；`str(err)` 是 `line N: <详情>`，以 `line N: ` 开头。
* 线程安全：所有 API 都不是线程安全的；同一 VM 实例并发调用构成数据竞争，结果未定义；规避：每线程独立 VM 实例，或调用方自行串行化。

---

祝你玩得开心。写自己的 FakeOS 时，先让最小循环跑起来，再一块一块加中断、特权、系统调用；出错就 `step` + 看 `pc`/寄存器/内存，比盯着代码猜快得多。
