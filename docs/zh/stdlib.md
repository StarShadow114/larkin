# 标准库

Larkin 自带一个小型标准库，使用 Larkin 自身（`stdlib/std/*.lk`）在本机原语
之上实现。标准库模块使用 `std::` 前缀导入，所有项目都可用，无需声明依赖。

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
| `version` | `fn version() -> Str` | 语言版本字符串（本版本为 `"0.2.1"`）。 |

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

## 7. `std::ast` —— 解析 Larkin 源码

AST 模块在运行期暴露编译器解析器。两个函数都接受 Larkin 源码文本并返回
AST 的 JSON 字符串。

### API

| 项目 | 签名 | 说明 |
|---|---|---|
| `dump` | `fn dump(source: Str) -> Str` | 解析 `source` 并返回 AST 的 JSON。 |
| `json` | `fn json(source: Str) -> Str` | `dump` 的别名。 |

### 示例

```larkin
import std::ast

fn main() -> Void {
    let tree = ast::dump("fn answer() -> Int { return 42 }")
    println(str(len(tree) > 0))
}
```

`ast::dump` 是尽力而为的：v0.2 不会把语法错误报告给调用者，返回的 JSON
描述解析器实际读到的内容。

## 8. `std::network` —— HTTP/HTTPS 客户端

基于 Python 标准库实现的客户端 HTTP/HTTPS 库。它从不启动服务器，也不
管理 cookie，重定向等行为沿用底层库默认值。

### API

| 项目 | 签名 | 说明 |
|---|---|---|
| `Response` | `class Response { let status: Str; let headers: Str; let body: Str }` | 响应值。 |
| `Response.text` | `fn text(self) -> Str` | 返回 `body`。 |
| `request` | `fn request(method: Str, url: Str, headers: Str, body: Str) -> Response` | 执行一次请求。 |
| `get` | `fn get(url: Str) -> Response` | 不带请求头的 `GET`。 |
| `post` | `fn post(url: Str, body: Str) -> Response` | 不带请求头的 `POST`。 |
| `get_with_headers` | `fn get_with_headers(url: Str, headers: Str) -> Response` | 带请求头的 `GET`。 |

`headers` 是换行分隔的 `Name: value` 字符串；`status` 是字符串（如
`"200"`）。网络失败（URL 非法、DNS 失败、连接错误、超时等）抛 `R0013`。

### 示例

```larkin
import std::network

fn main() -> Void {
    let response = network::get("https://example.com/")
    println(response.status)
    println(str(len(response.body) > 0))
}
```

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

## 10. 错误与限制

| 错误码 | 抛出方 | 含义 |
|---|---|---|
| `R0012` | `std::io`、`std::os` | 文件系统操作失败。 |
| `R0013` | `std::network`、`std::crawler` | HTTP/HTTPS 请求失败。 |
| `R0014` | `std::json` | JSON 解析/序列化失败。 |
| `R0015` | `std::base64` | Base64 解码失败。 |

v0.2 的限制：

* 没有 HTTP 服务器、cookie 容器、流式响应体、自定义 TLS 配置或重定向策略。
* JSON 是动态的（`Any`），没有静态类型的对象/数组 API。
* `std::ast` 不向调用者暴露语法错误。
* 爬虫不解析相对链接，也不递归。
* 标准库模块与用户模块一样按需编译；首次构建会写入常规增量缓存条目。

## 11. 运行时辅助（指针与内存）

指针与内存块是语言运行时特性，不属于 `std` 模块：`&x`、`*p`、
`mem_alloc`、`mem_read`、`mem_write`、`mem_len` 和 `mem_free` 无需导入即可
使用。语义与安全规则（`R0010`/`R0011`）见
[v0.2 新特性](v0.2.md)。
