# Standard Library

Larkin ships a small standard library implemented in Larkin itself
(`stdlib/std/*.lk`) on top of native primitives. The modules are imported with
the `std::` prefix and are available to every project without declaring a
dependency. Third-party packages are separate: they are installed by `lmm` into
`.larkin-venv` and imported under their own package names; see
[lmm.md](lmm.md). VirtualASM (`vas`) is such an official extension package, not
part of the standard library; see [vas/index.md](vas/index.md).

## 1. Importing the standard library

Use the normal module import forms. The last path segment becomes the module
binding, and members are accessed with `::`.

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

`std::io` exports the class `File` and the functions `open`, `read_file`,
`write_file`, `append_file` and `exists`; all other modules export plain
functions. Named imports (`import { File } from std::io`) work as usual.

## 2. `std::io` — files and streams

`File` is a reference class wrapping an open file handle. It also defines
`enter` and `exit`, so it works with `with` and is closed even on exceptions.
UTF-8 is used for all text.

### API

| Item | Signature | Description |
|---|---|---|
| `File` | `class File { let handle: Int }` | Open file wrapper; `handle` is assigned by `init`. |
| `open` | `fn open(path: Str, mode: Str) -> File` | Open `path`; `mode` uses Python-style `"r"`, `"w"`, `"a"` (binary modes are not exposed). |
| `read_file` | `fn read_file(path: Str) -> Str` | Read the whole file as text and close it. |
| `write_file` | `fn write_file(path: Str, text: Str) -> Void` | Truncate/create and write text. |
| `append_file` | `fn append_file(path: Str, text: Str) -> Void` | Append text. |
| `exists` | `fn exists(path: Str) -> Bool` | True when the path exists. |
| `File.read` | `fn read(self) -> Str` | Read from the current position to the end. |
| `File.read_line` | `fn read_line(self) -> Str` | Read one line, including its trailing newline. |
| `File.write` | `fn write(self, text: Str) -> Void` | Write text at the current position and flush. |
| `File.close` | `fn close(self) -> Void` | Close the handle; closing twice is harmless. |
| `File.enter` | `fn enter(self) -> File` | Return `self` for `with`. |
| `File.exit` | `fn exit(self) -> Void` | Close the file; called by `with` while unwinding. |

### Example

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

I/O failures (missing file, permission denied, invalid mode, ...) raise a
runtime error with code `R0012`.

## 3. `std::os` — environment and filesystem

Operating-system helpers. Paths are ordinary `Str` values; there is no `Path`
type in v0.2.

### API

| Item | Signature | Description |
|---|---|---|
| `getenv` | `fn getenv(name: Str) -> Str` | Environment variable value, or `""` when unset. |
| `setenv` | `fn setenv(name: Str, value: Str) -> Void` | Set an environment variable for the current process. |
| `getcwd` | `fn getcwd() -> Str` | Current working directory. |
| `chdir` | `fn chdir(path: Str) -> Void` | Change the working directory. |
| `listdir` | `fn listdir(path: Str) -> [Str]` | Sorted directory entries (names, not full paths). |
| `exists` | `fn exists(path: Str) -> Bool` | True when the path exists. |
| `mkdir` | `fn mkdir(path: Str) -> Void` | Create a directory and missing parents. |
| `remove` | `fn remove(path: Str) -> Void` | Remove a file. |
| `args` | `fn args() -> [Str]` | Program arguments (same values as `main(argv)`). |

### Example

```larkin
import std::os

fn main() -> Void {
    os::setenv("LARKIN_DEMO", "42")
    println(os::getenv("LARKIN_DEMO"))
    println(os::getcwd())
    println(str(len(os::listdir("."))))
}
```

Filesystem failures raise `R0012`.

## 4. `std::sys` — process information

### API

| Item | Signature | Description |
|---|---|---|
| `argv` | `fn argv() -> [Str]` | Command-line arguments. |
| `exit` | `fn exit(code: Int) -> Void` | Exit immediately with `code`. |
| `platform` | `fn platform() -> Str` | `"windows"` on Windows, otherwise `"unix"`. |
| `version` | `fn version() -> Str` | Language version string (`"0.2.5-Snapshot3"` in this release). |

### Example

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

## 5. `std::json` — dynamic JSON values

Parsed JSON is represented as an opaque `Any` value (object, array, string,
number, boolean or nil). The helpers below query it; there is no statically
typed JSON tree yet.

### API

| Item | Signature | Description |
|---|---|---|
| `parse` | `fn parse(text: Str) -> Any` | Parse JSON text. Invalid input raises `R0014`. |
| `stringify` | `fn stringify(value: Any) -> Str` | Serialise a JSON-compatible value. |
| `get` | `fn get(value: Any, key: Str) -> Any` | Object member by key; `nil` when absent or when `value` is not an object. |
| `array_len` | `fn array_len(value: Any) -> Int` | Length of an array, object or string; `0` for other values. |
| `array_get` | `fn array_get(value: Any, index: Int) -> Any` | Array element; `nil` when out of range. |
| `as_str` | `fn as_str(value: Any) -> Str` | Display the value as text. |
| `as_int` | `fn as_int(value: Any) -> Int` | Convert a number value to `Int`. |

### Example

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

`stringify` output is compact (`[1,2,3]`), not pretty-printed.

## 6. `std::base64` — text encoding

### API

| Item | Signature | Description |
|---|---|---|
| `encode` | `fn encode(text: Str) -> Str` | Base64-encode the UTF-8 bytes of `text`. |
| `decode` | `fn decode(text: Str) -> Str` | Decode Base64 into UTF-8 text. Invalid input raises `R0015`. |

### Example

```larkin
import std::base64

fn main() -> Void {
    let encoded = base64::encode("larkin")
    println(encoded)
    println(base64::decode(encoded))
}
```

## 7. `std::ast` — parsing and formatting Larkin source

The AST module exposes the compiler's front end at runtime. All functions
accept source text; JSON results are stable machine-readable strings.

### API

| Item | Signature | Description |
|---|---|---|
| `dump` | `fn dump(source: Str) -> Str` | Parse `source` and return the AST as JSON. |
| `json` | `fn json(source: Str) -> Str` | Alias of `dump`. |
| `tokens` | `fn tokens(source: Str) -> Str` | Lex `source`; return `{tokens:[{kind,text,value,line,column}],ok}` as JSON. |
| `validate` | `fn validate(source: Str) -> Bool` | True when the source lexes and parses without errors. |
| `format` | `fn format(source: Str) -> Str` | Format source with the compiler formatter; invalid input is returned unchanged. |
| `symbols` | `fn symbols(source: Str) -> Str` | Return the top-level declaration outline as JSON. |
| `diagnostics` | `fn diagnostics(source: Str) -> Str` | Return lexical/parser diagnostics as JSON (`code`, `line`, `column`, `message`). |

### Example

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

`validate`/`diagnostics` cover lexing and parsing; type checking a fragment
still requires a project context (`larkin check`).

## 8. `std::network` — HTTP client and TCP client/server

The runtime implementation lives in Python (`larkin/network_backend.py`). The
module keeps the v0.2 HTTP client API and adds raw TCP servers/connections for
custom text or binary payloads. 0.2.5-Snapshot2 adds HTTP verb wrappers, URL
escaping, DNS resolution, non-blocking TCP polls and UDP datagrams.

### API

| Item | Signature | Description |
|---|---|---|
| `Response` | `class Response { status, headers, body: Str }` | HTTP text response. |
| `BinaryResponse` | `class BinaryResponse { status, headers, body_base64: Str }` | HTTP response with a Base64 body. |
| `request` | `fn request(method: Str, url: Str, headers: Str, body: Str) -> Response` | One HTTP request. |
| `request_timeout` | `fn request_timeout(method, url, headers, body, timeout_ms: Int) -> Response` | HTTP request with a timeout. |
| `request_bytes` | `fn request_bytes(method, url, headers, body_base64: Str, timeout_ms: Int) -> BinaryResponse` | HTTP request with a Base64 body; response body is Base64. |
| `get` / `post` / `get_with_headers` | as in v0.2 | Convenience HTTP wrappers. |
| `Server` | `class Server { handle: Int }` | Bound listening socket. |
| `Server.port` | `fn port(self) -> Int` | Actual bound port (use port `0` for an ephemeral port). |
| `Server.accept` | `fn accept(self) -> Connection` | Block until one connection arrives. |
| `Server.settimeout` | `fn settimeout(self, milliseconds: Int) -> Void` | Accept timeout; `0` means blocking. |
| `Server.close` | `fn close(self) -> Void` | Close the listener. |
| `Connection` | `class Connection { handle: Int }` | Accepted or outgoing connection. |
| `Connection.send` | `fn send(self, text: Str) -> Void` | Send UTF-8 text. |
| `Connection.send_base64` | `fn send_base64(self, data: Str) -> Void` | Send raw bytes decoded from Base64. |
| `Connection.recv` | `fn recv(self, limit: Int) -> Str` | Receive up to `limit` bytes, decoded as UTF-8. |
| `Connection.recv_base64` | `fn recv_base64(self, limit: Int) -> Str` | Receive raw bytes, returned as Base64. |
| `Connection.settimeout` / `close` | `fn settimeout(self, ms) -> Void` / `fn close(self) -> Void` | Socket options / close. |
| `listen` | `fn listen(host: Str, port: Int) -> Server` | Bind and listen on TCP. |
| `connect` | `fn connect(host: Str, port: Int) -> Connection` | Open a TCP connection. |
| `put` / `patch` / `delete` / `head` | `fn ...(url, body?) -> Response` | HTTP verb wrappers. |
| `get_timeout` / `post_timeout` | timed wrappers | GET/POST with `timeout_ms`. |
| `resolve` | `fn resolve(host: Str) -> [Str]` | DNS addresses for a host. |
| `url_encode` / `url_decode` | `fn ...(text: Str) -> Str` | Percent escaping. |
| `query` | `fn query(parts: [Str]) -> Str` | Join escaped query parts with `&`. |
| `Connection.peer` / `local` / `available` | `fn ...(self) -> Str`/`Int` | Addresses and readiness poll. |
| `Server.try_accept` / `local` | `fn try_accept(self) -> Connection?` / `fn local(self) -> Str` | Non-blocking accept (`nil` when idle) and bound address. |
| `UdpSocket` / `listen_udp` | `class UdpSocket { handle: Int }` / `fn listen_udp(host, port) -> UdpSocket` | UDP socket. |
| `UdpSocket.send` / `recv` / `*_base64` | text or `[source, payload]` | Datagrams; `recv` returns `[source, payload]`. |

Headers use newline-separated `Name: value`. Network failures raise `R0013`.
The VM is single-threaded: `accept`/`recv` block until data or the configured
timeout; handle one connection at a time, or use the Python bridge for threaded
servers.

### Example — HTTP client

```larkin
import std::network

fn main() -> Void {
    let response = network::get("https://example.com/")
    println(response.status)
    println(str(len(response.body) > 0))
}
```

### Example — TCP server and custom payload

```larkin
import std::network

fn main() -> Void {
    let server = network::listen("127.0.0.1", 0)
    println(str(server.port()))       // tell a client where to connect
    let conn = server.accept()
    let payload = conn.recv(4096)
    conn.send("echo:" + payload)
    conn.close()
    server.close()
}
```

## 9. `std::crawler` — simple link extraction
## 9. `std::crawler` — simple link extraction

### API

| Item | Signature | Description |
|---|---|---|
| `links` | `fn links(html: Str) -> [Str]` | Extract every `href="..."` value with simple string scanning. |
| `crawl` | `fn crawl(url: Str, depth: Int) -> [Str]` | Fetch one page when `depth > 0` and return the page URL followed by its links. |

The crawler is deliberately minimal: it does not resolve relative URLs, does
not recurse beyond the first page, and does not parse HTML. `depth <= 0`
returns an empty array. Network failures from the underlying request raise
`R0013`.

### Example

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

## 10. `std::py` — Python bridge

The Python bridge is optional; it is not needed by programs that do not import
it. It is not a sandbox: imported Python code runs with full Python builtins in
the same process. Only use trusted code.

### API

| Function | Signature | Description |
|---|---|---|
| `import_module` | `fn import_module(name: Str) -> Any` | Import a module and return an opaque handle. |
| `call` | `fn call(target: Any, name: Str, args: [Any]) -> Any` | Call `target.name(*args)`. |
| `call_value` | `fn call_value(function: Any, args: [Any]) -> Any` | Call an opaque callable value. |
| `getattr` | `fn getattr(target: Any, name: Str) -> Any` | Read a module/object attribute. |
| `setattr` | `fn setattr(target: Any, name: Str, value: Any) -> Void` | Set an attribute. |
| `eval` | `fn eval(code: Str) -> Any` | Evaluate a Python expression. |
| `run_code` | `fn run_code(code: Str) -> Void` | Execute Python statements. |
| `to_str` | `fn to_str(value: Any) -> Str` | Python `str(value)`. |
| `to_int` | `fn to_int(value: Any) -> Int` | Python `int(value)`. |
| `to_float` | `fn to_float(value: Any) -> Float` | Python `float(value)`. |
| `to_bool` | `fn to_bool(value: Any) -> Bool` | Python `bool(value)`. |
| `is_none` | `fn is_none(value: Any) -> Bool` | True for Python `None`. |
| `type_name` | `fn type_name(value: Any) -> Str` | Python type name. |

Primitive values, arrays and JSON-like mappings cross the boundary
automatically; other Python objects remain opaque `Any` handles. Failures raise
**R0016**. See [v0.2.2](version/v0.2.2.md) for the full mapping and the Python embedding
API.

### Example

```larkin
import std::py

fn main() -> Void {
    let math = py::import_module("math")
    println(str(py::call(math, "sqrt", [81.0])))   // 9.0
    println(str(py::eval("6 * 7")))                 // 42
}
```

## 11. Errors and limitations

| Code | Raised by | Meaning |
|---|---|---|
| `R0012` | `std::io`, `std::os` | File-system operation failed. |
| `R0013` | `std::network`, `std::crawler` | HTTP/HTTPS request failed. |
| `R0014` | `std::json`, `std::yml` | JSON/YAML parse/serialise failed. |
| `R0015` | `std::base64` | Base64 decoding failed. |
| `R0016` | `std::py` | Python bridge call, conversion or import failed. |

Limitations in v0.2:

* No built-in HTTP server/framework: raw TCP servers are available, but HTTP
  request parsing/response writing is the program's responsibility.
* No cookie jar, streaming body API, custom TLS configuration or redirect
  policy.
* JSON is dynamic (`Any`) and has no statically typed object/array API.
* `std::ast` does not surface syntax errors to the caller.
* The crawler does not resolve relative links or recurse.
* Standard-library modules are compiled on demand like user modules; the first
  build writes normal incremental-cache entries.

## 12. Runtime helpers (pointer and memory)

Pointers and memory blocks are language runtime features, not a `std` module:
`&x`, `*p`, `mem_alloc`, `mem_read`, `mem_write`, `mem_len` and `mem_free` are
available without imports. See [What's New in v0.2](version/v0.2.md) for their
semantics and safety rules (`R0010`/`R0011`).


## 13. `std::time` — clocks and sleeping

| Function | Signature | Description |
|---|---|---|
| `now` | `fn now() -> Float` | Current Unix time in seconds (fractional). |
| `unix_ms` | `fn unix_ms() -> Int` | Current Unix time in milliseconds. |
| `sleep_ms` | `fn sleep_ms(milliseconds: Int) -> Void` | Sleep; negative values raise `R0008`. |
| `format` | `fn format(unix: Float, format: Str) -> Str` | Local-time `strftime` formatting. |
| `iso8601` | `fn iso8601(unix: Float) -> Str` | Local ISO-8601 timestamp (seconds precision). |

Time is wall-clock and affected by system clock changes; it is not a monotonic
timer.

## 14. `std::random` — pseudo-random numbers

| Function | Signature | Description |
|---|---|---|
| `seed` | `fn seed(value: Int) -> Void` | Seed the process-wide generator. |
| `int` | `fn int(low: Int, high: Int) -> Int` | Inclusive random integer. |
| `float` | `fn float() -> Float` | Uniform float in `[0, 1)`. |
| `choice` | `fn choice(values: [Any]) -> Any` | One random element (empty array raises `R0008`). |
| `shuffle` | `fn shuffle(values: [Any]) -> [Any]` | Return a shuffled copy. |

This generator is reproducible after `seed` but is **not cryptographic**; use
`std::hash`/Python `secrets` for security-sensitive randomness.

## 15. `std::path` — path string helpers

| Function | Signature | Description |
|---|---|---|
| `join` | `fn join(left: Str, right: Str) -> Str` | Join two path components. |
| `basename` | `fn basename(path: Str) -> Str` | Final component. |
| `dirname` | `fn dirname(path: Str) -> Str` | Parent component. |
| `extname` | `fn extname(path: Str) -> Str` | Extension including the leading dot. |
| `abspath` | `fn abspath(path: Str) -> Str` | Absolute path. |
| `normpath` | `fn normpath(path: Str) -> Str` | Normalise `..`/`.` components. |
| `exists` | `fn exists(path: Str) -> Bool` | True when the path exists. |

Paths use the host OS separator; Windows and POSIX projects can therefore
produce different strings.

## 16. `std::hash` — hashes of UTF-8 text

| Function | Signature | Description |
|---|---|---|
| `sha256` / `sha1` / `md5` | `fn ...(text: Str) -> Str` | Lowercase hexadecimal digest. |
| `crc32` | `fn crc32(text: Str) -> Int` | Unsigned 32-bit CRC. |

Hashes are one-way and operate on UTF-8 bytes. MD5/SHA-1 are provided for
interoperability and checksums, not for new security designs.


## 17. `std::isyu` — run another Larkin or `.lks` script

ISYU stands for **"I'm Starting You Up"**. It runs another Larkin program or a
standalone `.lks` script from inside Larkin, similar to Python's `runpy`.

A `.lks` script executes its top-level statements **top-down**; it does not need
`fn main` and does not need a `project.yml`. Top-level `fn`/`struct`/`enum`/
`class`/`type`/`import` declarations are lifted to module declarations, while
other top-level statements run in order inside a synthetic `__script` function.
Top-level `let`/`mut` bindings are local to that script (functions do not see
them unless passed as arguments).

| Function | Signature | Description |
|---|---|---|
| `run` / `start` | `fn run(path: Str) -> Int` | Run a `.lks` file, `.lk` file or project; return its exit code. |
| `run_code` / `start_code` | `fn run_code(source: Str) -> Int` | Run script source top-down. |
| `capture` | `fn capture(path: Str) -> Str` | Run a path and return its stdout (plus stderr on failure). |
| `capture_code` | `fn capture_code(source: Str) -> Str` | Run source and return its stdout. |

Output of nested scripts is written to the current process's stdout/stderr.
Compilation/runtime failures are printed and reflected by the returned exit
code (`1`); ISYU does not abort the caller. Nested runs may themselves import
`std::isyu`.

```larkin
import std::isyu

fn main() -> Void {
    let code = "let x = 2\nprintln(str(x * 3))"
    println("exit " + str(isyu::run_code(code)))   // prints 6, then exit 0
    println(isyu::capture_code("println(\"captured\")"))
}
```

```larkin
# tool.lks — no fn main, no project.yml
println("hello from a script")
```

```sh
larkin run tool.lks
```

## 18. `std::thread` — VM threads

Threads run Larkin functions on the **same VM**. Each thread has its own call
stack and locals; module globals and lazy cells are shared. Globals are plain
values, so concurrent writes are not atomic; there is no built-in mutex yet.

| Item | Signature | Description |
|---|---|---|
| `spawn` | `fn spawn(function: Any, args: [Any]) -> Thread` | Start a function on a new daemon thread. |
| `Thread.join` | `fn join(self) -> Void` | Wait for the thread; surfaces its failure as `R0017`. |
| `Thread.is_alive` | `fn is_alive(self) -> Bool` | Whether the thread is still running. |
| `count` | `fn count() -> Int` | Number of live spawned threads. |
| `current_id` | `fn current_id() -> Int` | OS thread identifier. |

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

Always `join` threads before the program exits to observe failures and avoid
losing output. The debugger only steps the main thread; worker threads run
without debugger stops.

## 19. `std::yml` — YAML subset values

Added in 0.2.5-Snapshot2. The module uses the same dependency-free YAML subset
as `project.yml` and `messages/*.yml`; parsed values are opaque `Any` values.

### API

| Item | Signature | Description |
|---|---|---|
| `parse` | `fn parse(text: Str) -> Any` | Parse a YAML document. |
| `parse_file` | `fn parse_file(path: Str) -> Any` | Read and parse a file. |
| `stringify` | `fn stringify(value: Any) -> Str` | Render block-style YAML. |
| `get` | `fn get(value: Any, key: Str) -> Any` | Mapping lookup (`nil` on miss). |
| `array_get` / `array_len` | `fn ...(value: Any, ...)` | Sequence access and length. |
| `keys` | `fn keys(value: Any) -> [Str]` | Mapping keys. |
| `kind_of` | `fn kind_of(value: Any) -> Str` | `map`, `seq`, `str`, `int`, `float`, `bool`, `null`. |
| `as_str` / `as_int` | conversions | Scalar conversion helpers. |

Parse errors reuse `R0014` with the line, column and YAML path from
`YamlError`. Anchors, aliases, tags, multiple documents and multi-line flow
collections are unsupported; the root must be a mapping or sequence for
`parse`, so a scalar produced by `stringify` cannot be read back.

### Example

```larkin
import std::yml

fn main() -> Void {
    let doc = yml::parse("name: demo\nports:\n  - 80\n  - 443\n")
    println(str(yml::get(doc, "name")))
    println(str(yml::array_get(yml::get(doc, "ports"), 1)))
    println(yml::stringify(doc))
}
```

## 20. `std::future` — task/future runtime for `async` / `await`

0.2.5-Snapshot2. `async f(args)` admits a named function call as a task and
evaluates to an `Int` handle; `await task` waits and yields an opaque `Any`.
This is a task/future model, not stackful coroutines: the synchronous stack VM
cannot suspend and later resume a bytecode frame, so `await` pumps the
scheduler while waiting.

| Function | Meaning |
|---|---|
| `wait(task)` / `wait_timeout(task, ms)` | Wait for a task and return its result. |
| `poll(task)` | `true` when the task has completed. |
| `run(limit)` | Drive the scheduler until all tasks finish or `limit` ticks. |
| `sleep(ms)` | Return a task that completes after `ms` milliseconds. |
| `all(tasks)` / `race(tasks)` | Wait for all tasks / return the first finished handle. |
| `cancel(task)` | Request cancellation of a pending task. |
| `count()` / `pending()` / `stats()` | Task counts and `[total, pending, done, cancelled, current_pid]`. |

## 21. `std::sched` — deterministic scheduler for FakeOS kernels

0.2.5-Snapshot2. Pure state: no OS threads, no clocks and no I/O, so a
VirtualASM `CALL_LK` kernel can drive it one tick at a time from an interrupt
handler. The same state machine admits `std::future` tasks. States are
`READY = 0`, `RUNNING = 1`, `BLOCKED = 2`, `DONE = 3`.

`create(quantum)` returns an independent `Scheduler`. Its methods are
`spawn(name, priority, quantum)`, `tick`, `run(limit)`, `grant`, `yield`,
`block`, `wake`, `finish`, `state`, `priority`, `set_priority`, `current`,
`quantum`, `close`, `stats` (`[tasks, ready, running, blocked, done, ticks,
switches]`) and `task_stats` (`[state, priority, quantum, ticks, switches]`).
Higher priority wins, with round-robin within a priority group; `grant`
authorises the selected task and returns `-1` when the queue is idle.

## 22. `std::zip` — ZIP archives

0.2.5-Snapshot3. A dependency-free wrapper over the host's `zipfile` module:
text entries are UTF-8 strings and binary payloads use Base64 strings (as with
`std::network` and `std::base64`). Archives are ordinary `.zip` files and can be
inspected with any ZIP tool.

| Function | Meaning |
|---|---|
| `entries(path)` | Entry names, in archive order, without duplicates. |
| `has(path, name)` | Whether an entry exists. |
| `read(path, name)` / `read_b64(path, name)` | Read an entry as UTF-8 text / Base64. |
| `write(path, name, text)` / `write_b64(path, name, data)` | Add or replace an entry with text / Base64 bytes. |
| `add_file(path, name, source)` | Add a local file under `name`. |
| `extract(path, dir)` | Extract all entries into `dir`; returns the written names. |

Entry names are slash-separated relative paths. Absolute paths, `.`/`..`
segments, empty segments and NUL characters are rejected; `extract` additionally
refuses any entry that would escape its destination directory (zip-slip
protection). Writing the same name twice appends a new entry: readers see the
last one, and `entries` reports the name once. Errors are catchable `R0012`
errors (`R0015` for invalid Base64), and the catalog stays at 149 codes through Snapshot 4 (152 in PreRelease1, 155 in PreRelease2).

```larkin
import std::zip
import std::base64

zip::write("out.zip", "hello.txt", "hello, larkin")
println(zip::read("out.zip", "hello.txt"))
zip::write_b64("out.zip", "bin.dat", base64::encode("bytes!"))
println(str(len(zip::entries("out.zip"))))
zip::extract("out.zip", "extracted")
```

## 23. `std::C` — C ABI bridge

Added in 0.3.1-Snapshot1-Phase5, `std::C` lets the Python line call C shared
libraries through `std::py` and the standard-library `ctypes`. It needs no
third-party package and no new VM builtins. The module exports `load`,
`symbol`, `argtypes`, `call_i64` and the `abs` wrapper:

```larkin
import std::C

fn main() -> Void {
    println(str(C::abs(-42)))   // 42, from libc's abs
}
```

The C++ line reaches the same ABI natively with `extern "C" fn` and
`larkin-cpp emit-obj`. Both paths, the type mapping and the current boundaries
are described in [C and C++ Interoperability](c-interop.md). A C call is
outside the VM: no bounds checks, no diagnostics and no crash isolation.
