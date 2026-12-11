# 增量编译

Larkin 把一个模块 = 一个 `.lk` 文件 = 一个编译单元。增量编译把每个单元的结果存入缓存，当
该单元及其依赖都未变化时复用缓存。缓存默认开启（`incremental.enabled: true`）。

## 1. 缓存内容

对每个单元，缓存保存：

* 单元的**序列化字节码**（函数、结构体、枚举、依赖）；
* 单元的**接口**——导出的签名与类型，也是依赖方唯一能看到的部分；
* 结果有效的**缓存键**；
* **依赖记录**：编译时用到了哪些其他单元，以及它们当时的接口哈希。

接口是缓存正确性的关键：依赖方会被另一个单元*公开签名*的变化所失效，但不受其内部实现
变化的影响。

## 2. 缓存键公式

单元缓存键是对以下内容按**此顺序**计算的 SHA-256 摘要：

1. 缓存格式标签 `larkin-cache-v2`；
2. 单元的**模块路径**（例如 `util::math`）；
3. 编译器版本；
4. `compiler.optimization` 级别；
5. `compiler.debug_info`；
6. `compiler.target`（`vm` 或 `native`）；
7. 目标三元组——`sys.platform` 与机器架构，渲染为 `platform-machine`；
8. 单元源文件内容的 SHA-256 哈希；
9. **所有传递依赖**的 `{依赖模块: 依赖接口哈希}` 排序列表。

形式化写法：

```text
key(unit) = SHA256(
    "larkin-cache-v2",
    unit_module_path,
    compiler_version, optimization, debug_info, target, target_triple,
    source_hash(unit),
    sorted(dep_module + ":" + interface_hash(dep) for dep in transitive_deps(unit))
)
```

由此可得：

* **模块路径是键的一部分。** 两个内容逐字节相同但属于不同模块的文件会得到不同的键，不会
  互相碰撞；一个单元的缓存条目绝不会被另一个模块复用。
* 任何改变生成代码的选项都会改变键，因此不同编译器版本或不同目标生成的缓存不会混用。
* 修改注释、私有辅助函数或函数*体*会重新编译该单元及其使用其字节码的单元，但只看到接口的
  依赖方接口哈希不变，只要它们自身源码未变就仍然命中缓存。
* 由于**传递**接口哈希也在键中，依赖链深处仅实现层面的修改不会使更高层、从未观察到该接口
  变化的单元失效。
* 给结构体加字段或修改函数参数类型会改变接口哈希，使所有依赖方失效。
* 调整导入顺序、添加文档注释或改空白会改变源码哈希，从而改变该单元自身的键，但不影响其他
  单元的键。

`interface_hash` 是单元 `Interface` 对象规范 JSON 编码的 SHA-256（函数、结构体、枚举、
特质、impl 签名，全部带限定名与完全解析后的类型）。JSON 编码是规范的——键顺序确定、类型
渲染确定——因此同一个接口总是得到相同的哈希。

## 3. 缓存布局

```text
.larkin-cache/
  manifest.json
  objects/<key>.json
  deps/<key>.d
  lock
```

`manifest.json`：

```json
{
  "format": 1,
  "compiler": "0.1.0",
  "units": {
    "main": {
      "key": "a1b2…",
      "deps": ["util::math"],
      "interface_hash": "9f8e…",
      "source_hash": "0c3d…"
    }
  }
}
```

`objects/<key>.json` 是序列化的单元：接口、函数、结构体、枚举与声明的依赖。每个键一个对象
文件，因此相同键的两个单元共享一个对象。

`deps/<key>.d` 是一个小 JSON 文件：

```json
{
  "unit": "main",
  "key": "a1b2…",
  "deps": {"util::math": "9f8e…", "util::text": "11cc…"},
  "interface_hash": "77aa…",
  "source_hash": "0c3d…"
}
```

它记录计算该键时生效的接口哈希，以及单元自身的键与哈希，使下一次构建能廉价地发现失效的
依赖。

`lock` 文件用于串行化并发构建，见下文。

## 4. 构建算法

按拓扑顺序（依赖在前）对每个单元执行：

1. 计算源码哈希，并按上述公式计算键。
2. 如果 `objects/<key>.json` 存在且能正确解码，则**命中**：加载该单元。
3. 否则**未命中**：重新编译该单元，写出对象与依赖记录，更新清单。
4. 在 `--verbose` 模式下输出缓存行。

每次未命中都会记录原因，并在括号中打印。典型原因：

```text
[miss] main        (no cached object)
[miss] util::math  (source changed)
[miss] util::str   (dependency interface changed: util::math)
[miss] util::text  (compiler version changed)
[miss] main        (target changed: vm -> native)
```

`larkin build --verbose` 的完整示例：

```text
[hit ] util::math
[hit ] util::text
[miss] util::str   (source changed)
[miss] main        (dependency interface changed: util::str)
wrote build/hello
```

**失效规则**小结：

| 变化 | 失效范围 |
|---|---|
| 单元源码字节 | 该单元；其依赖方会按新接口哈希重新核对 |
| 单元导出签名（接口哈希） | 所有传递依赖方 |
| 仅私有函数体或注释 | 仅该单元 |
| 编译器版本 / optimization / debug_info / target / 目标三元组 | 全部 |
| 缓存格式标签（`larkin-cache-v2`）变更 | 全部 |
| 文件的模块路径 | 仅该单元（产生新键） |
| `project.yml` 的 `output` 或仅元数据 | 缓存不受影响 |
| 对象文件损坏 | 仅该单元（**W0611**） |
| 缓存格式版本变化 | 全部（**W0612**） |

## 5. 锁

同一项目中的两个构建不能同时写缓存，因此构建会获取 `.larkin-cache/lock` 上的独占锁。

* 锁用 `O_EXCL`（不存在才创建）**原子地**创建，两个进程之间没有竞争。
* 内容为 JSON：持有者的 **PID** 与 ISO-8601 时间戳：

```json
{"pid": 4242, "time": "2026-01-31T12:00:00Z"}
```

* 如果锁已存在，构建最多等待 `incremental.lock_timeout_ms`（默认 5000 毫秒）让持有者
  释放。
* 超时后构建以 **E0610** 失败，并报告持有者 PID 与超时时间：

```text
error[E0610]: Cache lock timeout after 5000 ms (held by PID 4242)
```

* 如果记录的 PID 已不存在（`os.kill(pid, 0)` 失败），锁被视为**过期**：它会被清理，构建
  继续，并报告 **W0610**。被遗弃或被截断的锁文件（例如崩溃留下的空文件或非法 JSON）在
  短暂宽限期后也按同样方式处理：

```text
warning[W0610]: Removed stale cache lock left by PID 4242
```

* 锁总是在 `finally` 块中释放，因此普通编译错误不会留下锁；只有进程被杀才会产生过期锁。
* 绝不会从仍存活的进程手中“抢走”锁：长时间的构建会被尊重，而不是被打断。

## 6. 损坏与过期缓存

两道安全网保护缓存内容：

* **对象损坏（W0611）**——文件存在但无法解码（写入被截断、手工修改、坏盘）。它会被删除并
  重新编译该单元，因此构建结果仍然正确。
* **缓存版本不匹配（W0612）**——清单中的 `format` 或 `compiler` 与当前编译器不符。整个
  缓存会被丢弃并从头重建。

两个警告都不需要处理。如果每次构建都持续损坏，问题在文件系统而不是 Larkin。

要强制完整重建，删除缓存目录：

```sh
rm -rf .larkin-cache
```

要完全关闭缓存，设置：

```yaml
incremental:
  enabled: false
```

## 7. 不缓存的内容

* 最终链接的程序与输出产物——它们由缓存单元组装，代价很低，而且每次成功构建都会重写。
* 单元的类型检查结果不会独立于字节码复用：只有键匹配时单元才命中，因此命中意味着它的
  字节码与接口都有效。
* 项目根目录之外的内容不会被缓存，但从依赖导入的对象会像本地单元一样参与哈希。

## 8. 实践提示

* 缓存按目标区分，因此在 `vm` 构建之后执行 `larkin build --target native` 会重新编译
  每个单元一次。经常切换目标时，可以为每个目标保留独立的缓存目录，或接受这一次性重编译。
* 公开签名变化时接口哈希会改变，这正是依赖方必须重新核对的时候。只修改函数体时依赖方仍
  可命中，尽管该单元自己的字节码会重新生成。
* `larkin check --verbose` 使用同样的缓存行，但只运行前端；未变化的单元可以同时跳过类型
  检查与代码生成。
