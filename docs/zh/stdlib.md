# 标准库

Larkin 自带一个小型标准库，使用 Larkin 自身（`stdlib/std/*.lk`）在本机原语
之上实现。标准库模块使用 `std::` 前缀导入，所有项目都可用，无需声明依赖。第三方包是另一套
机制：由 `lmm` 安装到 `.larkin-venv`，并以各自的包名导入；见 [lmm.md](lmm.md)。VirtualASM
（`vas`）就是这样一个官方扩展包，不属于标准库；见 [vas/index.md](vas/index.md)。

## 1. 导入标准库

使用普通的模块导入形式。路径最后一段成为模块绑定名，成员用 `::` 访问。

```larkin
import std::io
import std::json
import { read_file } from std::io

fn main() -> Void {
    io::write_file("hello.txt", "hello")
    println(read_file("hello.txt"))
    let value = json::parse("[1, 2, 3]")
    println(str(json::array_len(value)))
}
```

`std::io` 导出类 `File` 以及函数 `open`、`read_file`、`write_file`、
`append_file`、`exists`；其他模块只导出普通函数。具名导入
（`import { File } from std::io`）同样可用。

## 2. `std::io` —— 文件与流

`File` 是包装已打开文件句柄的引用类，定义了 `enter` 与 `exit`，因此可配合
`with` 使用，即使发生异常也会关闭。所有文本均按 UTF-8 处理。

### API

| 项目 | 签名 | 说明 |
|---|---|---|
| `File` | `class File { let handle: Int }` | 打开的文件包装；`handle` 由 `init` 赋值。 |
| `open` | `fn open(path: Str, mode: Str) -> File` | 打开 `path`；`mode` 使用 Python 风格 `"r"`、`"w"`、`"a"`（不暴露二进制模式）。 |
| `read_file` | `fn read_file(path: Str) -> Str` | 一次读取整个文件并关闭。 |
| `write_file` | `fn write_file(path: Str, text: Str) -> Void` | 截断/创建文件并写入文本。 |
| `append_file` | `fn append_file(path: Str, text: Str) -> Void` | 追加文本。 |
| `exists` | `fn exists(path: Str) -> Bool` | 路径存在时返回 `true`。 |
| `File.read` | `fn read(self) -> Str` | 从当前位置读到文件末尾。 |
| `File.read_line` | `fn read_line(self) -> Str` | 读取一行，包含行尾换行符。 |
| `File.write` | `fn write(self, text: Str) -> Void` | 在当前位置写入文本并刷新。 |
| `File.close` | `fn close(self) -> Void` | 关闭句柄；重复关闭不会报错。 |
| `File.enter` | `fn enter(self) -> File` | 为 `with` 返回 `self`。 |
| `File.exit` | `fn exit(self) -> Void` | 关闭文件；`with` 在异常展开时也会调用。 |

### 示例

```larkin
import std::io

fn main() -> Void {
    io::write_file("data.txt", "first line\nsecond line\n")

    with io::open("data.txt", "r") as file {
        println(file.read_line())
        println(file.read())
    }

    println(str(io::exists("data.txt")))
}
```

文件不存在、权限不足、模式非法等 I/O 失败会抛出运行期错误 `R0012`。

## 3. `std::os` —— 环境与文件系统

操作系统辅助函数。路径就是普通 `Str`；v0.2 没有独立的 `Path` 类型。

### API

| 项目 | 签名 | 说明 |
|---|---|---|
| `getenv` | `fn getenv(name: Str) -> Str` | 环境变量值；未设置时返回 `""`。 |
| `setenv` | `fn setenv(name: Str, value: Str) -> Void` | 为当前进程设置环境变量。 |
| `getcwd` | `fn getcwd() -> Str` | 当前工作目录。 |
| `chdir` | `fn chdir(path: Str) -> Void` | 切换工作目录。 |
| `listdir` | `fn listdir(path: Str) -> [Str]` | 排序后的目录项（名称而非完整路径）。 |
| `exists` | `fn exists(path: Str) -> Bool` | 路径存在时返回 `true`。 |
| `mkdir` | `fn mkdir(path: Str) -> Void` | 创建目录及缺失的父目录。 |
| `remove` | `fn remove(path: Str) -> Void` | 删除文件。 |
| `args` | `fn args() -> [Str]` | 程序参数（与 `main(argv)` 相同）。 |

### 示例

```larkin
import std::os

fn main() -> Void {
    os::setenv("LARKIN_DEMO", "42")
    println(os::getenv("LARKIN_DEMO"))
    println(os::getcwd())
    println(str(len(os::listdir("."))))
}
```

文件系统失败会抛出 `R0012`。

## 4. `std::sys` —— 进程信息

### API

| 项目 | 签名 | 说明 |
|---|---|---|
| `argv` | `fn argv() -> [Str]` | 命令行参数。 |
| `exit` | `fn exit(code: Int) -> Void` | 立即以 `code` 退出。 |
| `platform` | `fn platform() -> Str` | Windows 返回 `"windows"`，其他平台返回 `"unix"`。 |
| `version` | `fn version() -> Str` | 语言版本字符串（本版本为 `"0.2.5-Snapshot3"`）。 |

### 示例

```larkin
import std::sys

fn main(argv: [Str]) -> Void {
    println(sys::version())
    println(sys::platform())
    if len(argv) > 0 {
        println(argv[0])
    }
}
```

## 5. `std::json` —— 动态 JSON 值

解析后的 JSON 表示为不透明的 `Any` 值（对象、数组、字符串、数字、布尔或
`nil`）。用下面的辅助函数查询；v0.2 还没有静态类型的 JSON 树。

### API

| 项目 | 签名 | 说明 |
|---|---|---|
| `parse` | `fn parse(text: Str) -> Any` | 解析 JSON 文本；非法输入抛 `R0014`。 |
| `stringify` | `fn stringify(value: Any) -> Str` | 序列化 JSON 兼容值。 |
| `get` | `fn get(value: Any, key: Str) -> Any` | 按 key 取对象成员；不存在或不是对象时返回 `nil`。 |
| `array_len` | `fn array_len(value: Any) -> Int` | 数组、对象或字符串的长度；其他值返回 `0`。 |
| `array_get` | `fn array_get(value: Any, index: Int) -> Any` | 数组元素；越界返回 `nil`。 |
| `as_str` | `fn as_str(value: Any) -> Str` | 把值显示为文本。 |
| `as_int` | `fn as_int(value: Any) -> Int` | 把数字值转换为 `Int`。 |

### 示例

```larkin
import std::json

fn main() -> Void {
    let document = json::parse("{\"name\": \"larkin\", \"tags\": [1, 2, 3]}")
    println(json::as_str(json::get(document, "name")))
    let tags = json::get(document, "tags")
    println(str(json::array_len(tags)))
    println(str(json::array_get(tags, 1)))
    println(json::stringify(tags))
}
```

`stringify` 输出为紧凑格式（如 `[1,2,3]`），不做美化缩进。

## 6. `std::base64` —— 文本编码

### API

| 项目 | 签名 | 说明 |
|---|---|---|
| `encode` | `fn encode(text: Str) -> Str` | 对 `text` 的 UTF-8 字节做 Base64 编码。 |
| `decode` | `fn decode(text: Str) -> Str` | 把 Base64 解码为 UTF-8 文本；非法输入抛 `R0015`。 |

### 示例

```larkin
import std::base64

fn main() -> Void {
    let encoded = base64::encode("larkin")
    println(encoded)
    println(base64::decode(encoded))
}
```

## 7. `std::ast` —— 解析与格式化 Larkin 源码

AST 模块在运行期暴露编译器前端。所有函数接受源码文本；JSON 结果是稳定的
机器可读字符串。

### API

| 项目 | 签名 | 说明 |
|---|---|---|
| `dump` | `fn dump(source: Str) -> Str` | 解析 `source` 并返回 AST 的 JSON。 |
| `json` | `fn json(source: Str) -> Str` | `dump` 的别名。 |
| `tokens` | `fn tokens(source: Str) -> Str` | 词法分析；返回 `{tokens:[{kind,text,value,line,column}],ok}` JSON。 |
| `validate` | `fn validate(source: Str) -> Bool` | 源码无词法/语法错误时返回 true。 |
| `format` | `fn format(source: Str) -> Str` | 用编译器格式化器格式化；非法输入原样返回。 |
| `symbols` | `fn symbols(source: Str) -> Str` | 返回顶层声明大纲 JSON。 |
| `diagnostics` | `fn diagnostics(source: Str) -> Str` | 返回词法/语法诊断 JSON（`code`、`line`、`column`、`message`）。 |

### 示例

```larkin
import std::ast

fn main() -> Void {
    let source = "fn answer() -> Int { return 42 }"
    println(str(ast::validate(source)))       // true
    println(ast::symbols(source))              // {"symbols":[...],"ok":true}
    println(ast::format("fn  x()->Void{}"))    // fn x() -> Void { }
    println(ast::tokens(source))               // token JSON
}
```

`validate`/`diagnostics` 覆盖词法与语法；对片段做类型检查仍需要项目上下文
（`larkin check`）。

## 8. `std::network` —— HTTP 客户端与 TCP 客户端/服务器

运行期实现位于 Python 的 `larkin/network_backend.py`。模块保留 v0.2 的
HTTP 客户端 API，并新增原始 TCP 服务器/连接，用于自定义文本或二进制 payload。
0.2.5-Snapshot2 新增 HTTP 动词封装、URL 转义、DNS 解析、非阻塞 TCP 轮询与 UDP 数据报。

### API

| 项目 | 签名 | 说明 |
|---|---|---|
| `Response` | `class Response { status, headers, body: Str }` | HTTP 文本响应。 |
| `BinaryResponse` | `class BinaryResponse { status, headers, body_base64: Str }` | Base64 body 的 HTTP 响应。 |
| `request` | `fn request(method: Str, url: Str, headers: Str, body: Str) -> Response` | 一次 HTTP 请求。 |
| `request_timeout` | `fn request_timeout(method, url, headers, body, timeout_ms: Int) -> Response` | 带超时的 HTTP 请求。 |
| `request_bytes` | `fn request_bytes(method, url, headers, body_base64: Str, timeout_ms: Int) -> BinaryResponse` | Base64 body 的 HTTP 请求；响应 body 为 Base64。 |
| `get` / `post` / `get_with_headers` | 同 v0.2 | HTTP 便捷封装。 |
| `Server` | `class Server { handle: Int }` | 已绑定监听 socket。 |
| `Server.port` | `fn port(self) -> Int` | 实际绑定端口（端口 `0` 表示临时端口）。 |
| `Server.accept` | `fn accept(self) -> Connection` | 阻塞直到一个连接到达。 |
| `Server.settimeout` | `fn settimeout(self, milliseconds: Int) -> Void` | accept 超时；`0` 表示阻塞。 |
| `Server.close` | `fn close(self) -> Void` | 关闭监听器。 |
| `Connection` | `class Connection { handle: Int }` | 已接受或主动发起的连接。 |
| `Connection.send` | `fn send(self, text: Str) -> Void` | 发送 UTF-8 文本。 |
| `Connection.send_base64` | `fn send_base64(self, data: Str) -> Void` | 发送 Base64 解码后的原始字节。 |
| `Connection.recv` | `fn recv(self, limit: Int) -> Str` | 接收最多 `limit` 字节，按 UTF-8 解码。 |
| `Connection.recv_base64` | `fn recv_base64(self, limit: Int) -> Str` | 接收原始字节并以 Base64 返回。 |
| `Connection.settimeout` / `close` | `fn settimeout(self, ms) -> Void` / `fn close(self) -> Void` | socket 选项/关闭。 |
| `listen` | `fn listen(host: Str, port: Int) -> Server` | 绑定并监听 TCP。 |
| `put` / `patch` / `delete` / `head` | `fn ...(url, body?) -> Response` | HTTP 动词封装。 |
| `get_timeout` / `post_timeout` | 带超时的封装 | 带 `timeout_ms` 的 GET/POST。 |
| `resolve` | `fn resolve(host: Str) -> [Str]` | 主机的 DNS 地址。 |
| `url_encode` / `url_decode` | `fn ...(text: Str) -> Str` | 百分号转义。 |
| `query` | `fn query(parts: [Str]) -> Str` | 用 `&` 拼接转义后的查询项。 |
| `Connection.peer` / `local` / `available` | `fn ...(self) -> Str`/`Int` | 地址与就绪轮询。 |
| `Server.try_accept` / `local` | `fn try_accept(self) -> Connection?` / `fn local(self) -> Str` | 非阻塞 accept（空闲返回 `nil`）与绑定地址。 |
| `UdpSocket` / `listen_udp` | `class UdpSocket { handle: Int }` / `fn listen_udp(host, port) -> UdpSocket` | UDP 套接字。 |
| `UdpSocket.send` / `recv` / `*_base64` | 文本或 `[source, payload]` | 数据报；`recv` 返回 `[source, payload]`。 |
| `connect` | `fn connect(host: Str, port: Int) -> Connection` | 打开 TCP 连接。 |

headers 使用换行分隔的 `Name: value`。网络失败抛 `R0013`。VM 是单线程的：
`accept`/`recv` 会阻塞直到数据或超时；一次处理一个连接，需要多线程服务器时
可结合 Python 桥接。

### 示例 —— HTTP 客户端

```larkin
import std::network

fn main() -> Void {
    let response = network::get("https://example.com/")
    println(response.status)
    println(str(len(response.body) > 0))
}
```

### 示例 —— TCP 服务器与自定义 payload

```larkin
import std::network

fn main() -> Void {
    let server = network::listen("127.0.0.1", 0)
    println(str(server.port()))       // 告诉客户端连接端口
    let conn = server.accept()
    let payload = conn.recv(4096)
    conn.send("echo:" + payload)
    conn.close()
    server.close()
}
```

## 9. `std::crawler` —— 简单链接提取
## 9. `std::crawler` —— 简单链接提取

### API

| 项目 | 签名 | 说明 |
|---|---|---|
| `links` | `fn links(html: Str) -> [Str]` | 用简单字符串扫描提取所有 `href="..."` 值。 |
| `crawl` | `fn crawl(url: Str, depth: Int) -> [Str]` | `depth > 0` 时抓取一页，返回页面 URL 后跟其链接。 |

爬虫刻意保持极简：不解析相对 URL、不递归超过第一页，也不解析 HTML。
`depth <= 0` 返回空数组；底层请求的网络失败抛 `R0013`。

### 示例

```larkin
import std::crawler

fn main() -> Void {
    let found = crawler::links("<a href=\"https://example.com\">example</a>")
    let index = 0
    while index < len(found) {
        println(found[index])
        index = index + 1
    }
}
```

## 10. `std::py` —— Python 桥接

Python 桥接是可选的；不导入它的程序无需关心。它不是沙箱：导入的 Python 代码
在同一进程中以完整 Python 内建能力运行。只使用可信代码。

### API

| 函数 | 签名 | 说明 |
|---|---|---|
| `import_module` | `fn import_module(name: Str) -> Any` | 导入模块并返回不透明句柄。 |
| `call` | `fn call(target: Any, name: Str, args: [Any]) -> Any` | 调用 `target.name(*args)`。 |
| `call_value` | `fn call_value(function: Any, args: [Any]) -> Any` | 调用不透明可调用值。 |
| `getattr` | `fn getattr(target: Any, name: Str) -> Any` | 读取模块/对象属性。 |
| `setattr` | `fn setattr(target: Any, name: Str, value: Any) -> Void` | 设置属性。 |
| `eval` | `fn eval(code: Str) -> Any` | 求值 Python 表达式。 |
| `run_code` | `fn run_code(code: Str) -> Void` | 执行 Python 语句。 |
| `to_str` | `fn to_str(value: Any) -> Str` | Python `str(value)`。 |
| `to_int` | `fn to_int(value: Any) -> Int` | Python `int(value)`。 |
| `to_float` | `fn to_float(value: Any) -> Float` | Python `float(value)`。 |
| `to_bool` | `fn to_bool(value: Any) -> Bool` | Python `bool(value)`。 |
| `is_none` | `fn is_none(value: Any) -> Bool` | 是否为 Python `None`。 |
| `type_name` | `fn type_name(value: Any) -> Str` | Python 类型名。 |

原始值、数组与类 JSON 映射自动跨界；其他 Python 对象保持为 `Any` 不透明句柄。
失败抛出 **R0016**。完整映射与 Python 嵌入 API 见 [v0.2.2](version/v0.2.2.md)。

### 示例

```larkin
import std::py

fn main() -> Void {
    let math = py::import_module("math")
    println(str(py::call(math, "sqrt", [81.0])))   // 9.0
    println(str(py::eval("6 * 7")))                 // 42
}
```

## 11. 错误与限制

| 错误码 | 抛出方 | 含义 |
|---|---|---|
| `R0012` | `std::io`、`std::os` | 文件系统操作失败。 |
| `R0013` | `std::network`、`std::crawler` | HTTP/HTTPS 请求失败。 |
| `R0014` | `std::json`、`std::yml` | JSON/YAML 解析/序列化失败。 |
| `R0015` | `std::base64` | Base64 解码失败。 |
| `R0016` | `std::py` | Python 桥接调用、转换或导入失败。 |

v0.2 的限制：

* 没有 HTTP 服务器、cookie 容器、流式响应体、自定义 TLS 配置或重定向策略。
* JSON 是动态的（`Any`），没有静态类型的对象/数组 API。
* `std::ast` 不向调用者暴露语法错误。
* 爬虫不解析相对链接，也不递归。
* 标准库模块与用户模块一样按需编译；首次构建会写入常规增量缓存条目。

## 12. 运行时辅助（指针与内存）

指针与内存块是语言运行时特性，不属于 `std` 模块：`&x`、`*p`、
`mem_alloc`、`mem_read`、`mem_write`、`mem_len` 和 `mem_free` 无需导入即可
使用。语义与安全规则（`R0010`/`R0011`）见
[v0.2 新特性](version/v0.2.md)。


## 13. `std::time` —— 时钟与休眠

| 函数 | 签名 | 说明 |
|---|---|---|
| `now` | `fn now() -> Float` | 当前 Unix 时间（秒，含小数）。 |
| `unix_ms` | `fn unix_ms() -> Int` | 当前 Unix 时间（毫秒）。 |
| `sleep_ms` | `fn sleep_ms(milliseconds: Int) -> Void` | 休眠；负值抛 `R0008`。 |
| `format` | `fn format(unix: Float, format: Str) -> Str` | 本地时间 `strftime` 格式化。 |
| `iso8601` | `fn iso8601(unix: Float) -> Str` | 本地 ISO-8601 时间戳（秒精度）。 |

时间基于系统墙钟，会受时钟调整影响；它不是单调计时器。

## 14. `std::random` —— 伪随机数

| 函数 | 签名 | 说明 |
|---|---|---|
| `seed` | `fn seed(value: Int) -> Void` | 为进程级生成器设种子。 |
| `int` | `fn int(low: Int, high: Int) -> Int` | 闭区间随机整数。 |
| `float` | `fn float() -> Float` | `[0, 1)` 均匀浮点数。 |
| `choice` | `fn choice(values: [Any]) -> Any` | 随机一个元素（空数组抛 `R0008`）。 |
| `shuffle` | `fn shuffle(values: [Any]) -> [Any]` | 返回打乱后的副本。 |

设置种子后可复现，但**不是密码学安全**的；安全敏感场景请用 `std::hash`
或 Python `secrets`。

## 15. `std::path` —— 路径字符串辅助

| 函数 | 签名 | 说明 |
|---|---|---|
| `join` | `fn join(left: Str, right: Str) -> Str` | 拼接两段路径。 |
| `basename` | `fn basename(path: Str) -> Str` | 最后一段。 |
| `dirname` | `fn dirname(path: Str) -> Str` | 父目录。 |
| `extname` | `fn extname(path: Str) -> Str` | 扩展名（含点）。 |
| `abspath` | `fn abspath(path: Str) -> Str` | 绝对路径。 |
| `normpath` | `fn normpath(path: Str) -> Str` | 规范化 `..`/`.`。 |
| `exists` | `fn exists(path: Str) -> Bool` | 路径存在时为 true。 |

路径使用宿主 OS 分隔符；Windows 与 POSIX 项目可能产生不同字符串。

## 16. `std::hash` —— UTF-8 文本哈希

| 函数 | 签名 | 说明 |
|---|---|---|
| `sha256` / `sha1` / `md5` | `fn ...(text: Str) -> Str` | 小写十六进制摘要。 |
| `crc32` | `fn crc32(text: Str) -> Int` | 无符号 32 位 CRC。 |

哈希是单向的，作用于 UTF-8 字节。MD5/SHA-1 供互操作与校验，不应用于新的
安全设计。


## 17. `std::isyu` —— 在 Larkin 中运行另一个 Larkin/`.lks` 脚本

ISYU 是 **“I'm Starting You Up”** 的缩写。它像 Python 的 `runpy` 一样，在
Larkin 内部运行另一个 Larkin 程序或独立 `.lks` 脚本。

`.lks` 脚本的顶层语句**从上到下**执行；不要求 `fn main`，也不要求
`project.yml`。顶层的 `fn`/`struct`/`enum`/`class`/`type`/`import` 声明会
提升为模块声明，其他顶层语句按顺序放进合成的 `__script` 函数执行。顶层
`let`/`mut` 绑定是该脚本的局部变量（函数不会自动看到它们，除非作为参数传入）。

| 函数 | 签名 | 说明 |
|---|---|---|
| `run` / `start` | `fn run(path: Str) -> Int` | 运行 `.lks`、`.lk` 或项目，返回退出码。 |
| `run_code` / `start_code` | `fn run_code(source: Str) -> Int` | 从上到下运行脚本源码。 |
| `capture` | `fn capture(path: Str) -> Str` | 运行路径并返回 stdout（失败时含 stderr）。 |
| `capture_code` | `fn capture_code(source: Str) -> Str` | 运行源码并返回 stdout。 |

嵌套脚本的输出写到当前进程的 stdout/stderr。编译/运行失败会打印错误并通过
返回码 `1` 反映；ISYU 不会中止调用者。嵌套脚本本身也可以导入 `std::isyu`。

```larkin
import std::isyu

fn main() -> Void {
    let code = "let x = 2\nprintln(str(x * 3))"
    println("exit " + str(isyu::run_code(code)))   // 输出 6，然后 exit 0
    println(isyu::capture_code("println(\"captured\")"))
}
```

```larkin
# tool.lks —— 不需要 fn main，也不需要 project.yml
println("hello from a script")
```

```sh
larkin run tool.lks
```

## 18. `std::thread` —— VM 多线程

线程在**同一个 VM**上运行 Larkin 函数。每个线程有自己的调用栈与局部变量；
模块全局变量与 lazy 单元共享。全局变量是普通值，并发写不是原子的；目前没有
内置 mutex。

| 项目 | 签名 | 说明 |
|---|---|---|
| `spawn` | `fn spawn(function: Any, args: [Any]) -> Thread` | 在新守护线程上启动函数。 |
| `Thread.join` | `fn join(self) -> Void` | 等待线程；失败以 `R0017` 抛出。 |
| `Thread.is_alive` | `fn is_alive(self) -> Bool` | 线程是否仍在运行。 |
| `count` | `fn count() -> Int` | 存活的派生线程数。 |
| `current_id` | `fn current_id() -> Int` | OS 线程标识。 |

```larkin
import std::thread

fn worker(n: Int) -> Void {
    mut sum = 0
    mut i = 0
    while i < n { sum += i; i += 1 }
    println("worker " + str(n) + " " + str(sum))
}

fn main() -> Void {
    let a = thread::spawn(worker, [4])
    let b = thread::spawn(worker, [6])
    a.join()
    b.join()
    println("remaining " + str(thread::count()))
}
```

程序退出前应 `join` 线程，以观察失败并避免丢失输出。调试器只单步主线程；
工作线程不会触发调试器停止。

## 19. `std::yml` —— YAML 子集值

0.2.5-Snapshot2 新增。该模块使用与 `project.yml`、`messages/*.yml` 相同的无依赖 YAML
子集；解析结果是不透明的 `Any` 值。

### API

| 项目 | 签名 | 说明 |
|---|---|---|
| `parse` | `fn parse(text: Str) -> Any` | 解析 YAML 文档。 |
| `parse_file` | `fn parse_file(path: Str) -> Any` | 读取并解析文件。 |
| `stringify` | `fn stringify(value: Any) -> Str` | 输出块式 YAML。 |
| `get` | `fn get(value: Any, key: Str) -> Any` | 映射查找（未命中返回 `nil`）。 |
| `array_get` / `array_len` | `fn ...(value: Any, ...)` | 序列访问与长度。 |
| `keys` | `fn keys(value: Any) -> [Str]` | 映射的键。 |
| `kind_of` | `fn kind_of(value: Any) -> Str` | `map`、`seq`、`str`、`int`、`float`、`bool`、`null`。 |
| `as_str` / `as_int` | 转换函数 | 标量转换辅助。 |

解析错误复用 `R0014`，并附带 `YamlError` 的行号、列号与 YAML 路径。锚点、别名、标签、
多文档与跨多行的流式集合不受支持；`parse` 要求根是映射或序列，因此 `stringify` 产出的
标量无法读回。

### 示例

```larkin
import std::yml

fn main() -> Void {
    let doc = yml::parse("name: demo\nports:\n  - 80\n  - 443\n")
    println(str(yml::get(doc, "name")))
    println(str(yml::array_get(yml::get(doc, "ports"), 1)))
    println(yml::stringify(doc))
}
```

## 20. `std::future` —— `async` / `await` 的任务/future 运行时

0.2.5-Snapshot2。`async f(args)` 将具名函数调用受理为任务并求值为 `Int` 句柄；
`await task` 等待并产生不透明的 `Any`。这是任务/future 模型而非栈式协程：同步栈 VM
不能挂起并随后恢复字节码帧，因此 `await` 等待期间持续拨动调度器。

| 函数 | 含义 |
|---|---|
| `wait(task)` / `wait_timeout(task, ms)` | 等待任务并返回结果。 |
| `poll(task)` | 任务完成时为 `true`。 |
| `run(limit)` | 驱动调度器直到全部任务完成或达到 `limit` 拍。 |
| `sleep(ms)` | 返回在 `ms` 毫秒后完成的任务。 |
| `all(tasks)` / `race(tasks)` | 等待全部任务 / 返回首个完成的句柄。 |
| `cancel(task)` | 请求取消待处理任务。 |
| `count()` / `pending()` / `stats()` | 任务计数与 `[total, pending, done, cancelled, current_pid]`。 |

## 21. `std::sched` —— 给 FakeOS 内核的确定性调度器

0.2.5-Snapshot2。纯状态：无操作系统线程、无时钟、无 I/O，因此 VirtualASM
`CALL_LK` 内核可在中断处理程序中按拍驱动。同一状态机也受理 `std::future` 任务。
状态为 `READY = 0`、`RUNNING = 1`、`BLOCKED = 2`、`DONE = 3`。

`create(quantum)` 返回独立的 `Scheduler`。其方法有
`spawn(name, priority, quantum)`、`tick`、`run(limit)`、`grant`、`yield`、
`block`、`wake`、`finish`、`state`、`priority`、`set_priority`、`current`、
`quantum`、`close`、`stats`（`[tasks, ready, running, blocked, done, ticks, switches]`）
与 `task_stats`（`[state, priority, quantum, ticks, switches]`）。
高优先级优先，同优先级组内轮转；`grant` 授权所选任务，队列空闲时返回 `-1`。

## 22. `std::zip` —— ZIP 归档

0.2.5-Snapshot3 新增。对宿主 `zipfile` 模块的无第三方依赖封装：文本条目为 UTF-8
字符串，二进制数据用 Base64 字符串表示（与 `std::network`、`std::base64` 一致）。
归档就是普通 `.zip` 文件，可用任意 ZIP 工具查看。

| 函数 | 含义 |
|---|---|
| `entries(path)` | 按归档顺序返回条目名，去重。 |
| `has(path, name)` | 判断条目是否存在。 |
| `read(path, name)` / `read_b64(path, name)` | 以 UTF-8 文本 / Base64 读取条目。 |
| `write(path, name, text)` / `write_b64(path, name, data)` | 以文本 / Base64 字节新增或覆盖条目。 |
| `add_file(path, name, source)` | 以 `name` 为名加入本地文件。 |
| `extract(path, dir)` | 解压全部条目到 `dir`，返回写出的文件名。 |

条目名是用斜杠分隔的相对路径。绝对路径、`.`/`..` 段、空段与 NUL 字符都会被拒绝；
`extract` 还拒绝任何会逃出目标目录的条目（zip-slip 防护）。重复写同名条目会追加
新条目：读取时得到最后一个，`entries` 只报告一次该名字。错误为可捕获的 `R0012`
（Base64 非法时为 `R0015`），到快照 4 诊断码目录仍为 149 个（预发布 1 为 152 个，预发布 2 为 155 个）。

```larkin
import std::zip
import std::base64

zip::write("out.zip", "hello.txt", "hello, larkin")
println(zip::read("out.zip", "hello.txt"))
zip::write_b64("out.zip", "bin.dat", base64::encode("bytes!"))
println(str(len(zip::entries("out.zip"))))
zip::extract("out.zip", "extracted")
```

## 23. `std::C` —— C ABI 桥接

`std::C` 于 0.3.1-Snapshot1-阶段五加入，让 Python 线通过 `std::py` 与标准库
`ctypes` 调用 C 共享库，不需要第三方包，也没有新增虚拟机内建函数。模块导出
`load`、`symbol`、`argtypes`、`call_i64` 和 `abs` 封装：

```larkin
import std::C

fn main() -> Void {
    println(str(C::abs(-42)))   // 42，来自 libc 的 abs
}
```

C++ 线用 `extern "C" fn` 与 `larkin-cpp emit-obj` 原生对接同一套 ABI。
两条路径、类型映射和当前边界见[与 C / C++ 互操作](c-interop.md)。
C 调用发生在虚拟机之外：没有边界检查、没有诊断，也没有崩溃隔离。
