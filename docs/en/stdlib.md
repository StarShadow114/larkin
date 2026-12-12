# Standard Library

Larkin ships a small standard library implemented in Larkin itself
(`stdlib/std/*.lk`) on top of native primitives. The modules are imported with
the `std::` prefix and are available to every project without declaring a
dependency.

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
| `version` | `fn version() -> Str` | Language version string (`"0.2.0"` in this release). |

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

## 7. `std::ast` — parsing Larkin source

The AST module exposes the compiler's parser at runtime. Both functions accept
Larkin source text and return the AST as a JSON string.

### API

| Item | Signature | Description |
|---|---|---|
| `dump` | `fn dump(source: Str) -> Str` | Parse `source` and return the AST as JSON. |
| `json` | `fn json(source: Str) -> Str` | Alias of `dump`. |

### Example

```larkin
import std::ast

fn main() -> Void {
    let tree = ast::dump("fn answer() -> Int { return 42 }")
    println(str(len(tree) > 0))
}
```

`ast::dump` is best effort: syntax errors are not reported to the caller in
v0.2, and the returned JSON describes whatever the parser could read.

## 8. `std::network` — HTTP/HTTPS client

A client-side HTTP/HTTPS library built on the Python standard library. It
never starts a server and does not manage cookies or redirects beyond the
underlying library defaults.

### API

| Item | Signature | Description |
|---|---|---|
| `Response` | `class Response { let status: Str; let headers: Str; let body: Str }` | Response value. |
| `Response.text` | `fn text(self) -> Str` | Return `body`. |
| `request` | `fn request(method: Str, url: Str, headers: Str, body: Str) -> Response` | Perform one request. |
| `get` | `fn get(url: Str) -> Response` | `GET` without headers. |
| `post` | `fn post(url: Str, body: Str) -> Response` | `POST` without headers. |
| `get_with_headers` | `fn get_with_headers(url: Str, headers: Str) -> Response` | `GET` with headers. |

`headers` is a newline-separated `Name: value` string. `status` is a string
such as `"200"`. Network failures raise `R0013` (invalid URL, DNS failure,
connection error, timeout, ...).

### Example

```larkin
import std::network

fn main() -> Void {
    let response = network::get("https://example.com/")
    println(response.status)
    println(str(len(response.body) > 0))
}
```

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

## 10. Errors and limitations

| Code | Raised by | Meaning |
|---|---|---|
| `R0012` | `std::io`, `std::os` | File-system operation failed. |
| `R0013` | `std::network`, `std::crawler` | HTTP/HTTPS request failed. |
| `R0014` | `std::json` | JSON parse/serialise failed. |
| `R0015` | `std::base64` | Base64 decoding failed. |

Limitations in v0.2:

* No HTTP server, cookie jar, streaming body, custom TLS configuration or
  redirect policy.
* JSON is dynamic (`Any`) and has no statically typed object/array API.
* `std::ast` does not surface syntax errors to the caller.
* The crawler does not resolve relative links or recurse.
* Standard-library modules are compiled on demand like user modules; the first
  build writes normal incremental-cache entries.

## 11. Runtime helpers (pointer and memory)

Pointers and memory blocks are language runtime features, not a `std` module:
`&x`, `*p`, `mem_alloc`, `mem_read`, `mem_write`, `mem_len` and `mem_free` are
available without imports. See [What's New in v0.2](v0.2.md) for their
semantics and safety rules (`R0010`/`R0011`).
