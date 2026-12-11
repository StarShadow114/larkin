# Incremental Builds

Larkin compiles one module = one `.lk` file = one compilation unit. Incremental
compilation stores each unit's result in a cache and reuses it when the unit and
everything it depends on are unchanged. The cache is on by default
(`incremental.enabled: true`).

## 1. What is cached

For each unit the cache stores:

* the unit's **serialized bytecode** (functions, structs, enums, dependencies),
* the unit's **interface** — the exported signatures and types, which is all a
  dependent unit is allowed to see,
* the **cache key** under which the result is valid,
* the **dependency record**: which other units were used and the interface hash
  each of them had at compile time.

The interface is what makes the cache sound: a dependent is invalidated by a
change to another unit's *public signature* but not by a change to its internals.

## 2. Cache key formula

The key of a unit is a SHA-256 digest over the following pieces, **in this
order**:

1. the cache format tag, `larkin-cache-v2`,
2. the unit's **module path** (for example `util::math`),
3. the compiler version,
4. the `compiler.optimization` level,
5. `compiler.debug_info`,
6. `compiler.target` (`vm` or `native`),
7. the target triple — `sys.platform` and the machine architecture, rendered as
   `platform-machine`,
8. the SHA-256 hash of the unit's source file content,
9. the sorted list of `{transitive_dep_module: dep_interface_hash}` entries for
   **all transitive** dependencies.

Formally:

```text
key(unit) = SHA256(
    "larkin-cache-v2",
    unit_module_path,
    compiler_version, optimization, debug_info, target, target_triple,
    source_hash(unit),
    sorted(dep_module + ":" + interface_hash(dep) for dep in transitive_deps(unit))
)
```

Consequences:

* **The module path is part of the key.** Two files with byte-identical content in
  different modules therefore get different keys instead of colliding; a unit's
  cache entry can never be reused for another module.
* Any option that changes generated code changes the key, so caches produced by
  different compiler versions or targets never mix.
* Changing a comment, a private helper, or a function *body* recompiles that unit
  and everything that uses the unit's bytecode, but dependents whose only
  knowledge of it is the interface still see the same `interface_hash` and stay
  cached as long as their own sources did not change.
* Because **transitive** interface hashes are in the key, an implementation-only
  change deep in the dependency chain does not invalidate units further up that
  never observed the changed interface.
* Adding a field to a struct or changing a function's parameter type changes the
  interface hash, which invalidates every dependent.
* Reordering imports, adding a doc comment or changing whitespace changes the
  source hash and therefore the unit's own key, but not other units' keys.

`interface_hash` is the SHA-256 of the canonical JSON encoding of the unit's
`Interface` object (functions, structs, enums, traits, impl signatures, all with
qualified names and fully resolved types). JSON encoding is canonical —
deterministic key order, deterministic type rendering — so the same interface
always hashes to the same value.

`interface_hash` is the SHA-256 of the canonical JSON encoding of the unit's
`Interface` object (functions, structs, enums, traits, impl signatures, all with
qualified names and fully resolved types). JSON encoding is canonical —
deterministic key order, deterministic type rendering — so the same interface
always hashes to the same value.

## 3. Cache layout

```text
.larkin-cache/
  manifest.json
  objects/<key>.json
  deps/<key>.d
  lock
```

`manifest.json`:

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

`objects/<key>.json` is the serialized unit: its interface, functions, structs,
enums and declared dependencies. One object file per key, so two units with the
same key share an object.

`deps/<key>.d` is a small JSON file:

```json
{
  "unit": "main",
  "key": "a1b2…",
  "deps": {"util::math": "9f8e…", "util::text": "11cc…"},
  "interface_hash": "77aa…",
  "source_hash": "0c3d…"
}
```

It records the interface hashes that were in effect when the key was computed,
together with the unit's own key and hashes, which is what lets the next build
detect an invalidated dependency cheaply.

The `lock` file serialises concurrent builds; see below.

## 4. Build algorithm

For every unit, in topological order (dependencies first):

1. Compute the source hash and the key from the formula above.
2. If `objects/<key>.json` exists and decodes correctly, **hit**: load the unit.
3. Otherwise **miss**: recompile the unit, write the object and dependency
   record, and update the manifest.
4. Emit the cache line in `--verbose` mode.

Every miss records a reason, which is printed in parentheses. Typical reasons:

```text
[miss] main        (no cached object)
[miss] util::math  (source changed)
[miss] util::str   (dependency interface changed: util::math)
[miss] util::text  (compiler version changed)
[miss] main        (target changed: vm -> native)
```

A full example of `larkin build --verbose`:

```text
[hit ] util::math
[hit ] util::text
[miss] util::str   (source changed)
[miss] main        (dependency interface changed: util::str)
wrote build/hello
```

**Invalidation rules**, summarised:

| Change | Invalidates |
|---|---|
| unit source bytes | that unit; its dependents are rechecked against the new interface hash |
| exported signature of a unit (interface hash) | all transitive dependents |
| private function body or comment only | that unit only |
| compiler version / optimization / debug_info / target / target triple | everything |
| cache format tag (`larkin-cache-v2`) bump | everything |
| module path of a file | that unit (new key) only |
| `project.yml` `output` or metadata only | nothing in the cache |
| corrupted object file | that unit only (**W0611**) |
| cache format version bump | everything (**W0612**) |

## 5. The lock

Two builds in the same project must not write the cache concurrently, so a build
takes an exclusive lock at `.larkin-cache/lock`.

* The lock is created **atomically** with `O_EXCL` (create-if-not-exists), so
  there is no race between two processes.
* Its content is JSON: the owner's **PID** and an ISO-8601 timestamp:

```json
{"pid": 4242, "time": "2026-01-31T12:00:00Z"}
```

* If the lock exists, the build waits up to `incremental.lock_timeout_ms`
  (default 5000 ms) for the holder to release it.
* On timeout the build fails with **E0610**, reporting the owner PID and the
  timeout:

```text
error[E0610]: Cache lock timeout after 5000 ms (held by PID 4242)
```

* If the recorded PID no longer exists (`os.kill(pid, 0)` fails), the lock is
  **stale**: it is removed, the build continues, and **W0610** is reported.
  Abandoned or truncated lock files (for example an empty file, or invalid JSON
  left by a crash) are treated the same way after a short grace period:

```text
warning[W0610]: Removed stale cache lock left by PID 4242
```

* The lock is always released in a `finally` block, so ordinary compile errors do
  not leave it behind; only a killed process can produce a stale lock.
* A lock is never "stolen" from a live process: a long build is respected, not
  interrupted.

## 6. Corrupted and stale caches

Two safety nets protect against bad cache contents:

* **Corrupted object (W0611)** — the file exists but cannot be decoded (truncated
  write, hand editing, bad disk). It is deleted and the unit is recompiled, so
  the build result is still correct.
* **Cache version mismatch (W0612)** — the manifest's `format` or `compiler` does
  not match this compiler. The whole cache is discarded and rebuilt from scratch.

Neither warning requires action. Persistent corruption on every build points at
the filesystem, not at Larkin.

To force a full rebuild, delete the cache directory:

```sh
rm -rf .larkin-cache
```

To disable the cache entirely, set:

```yaml
incremental:
  enabled: false
```

## 7. What is *not* cached

* The final linked program and the output artefact — they are cheap to assemble
  from cached units and are rewritten on every successful build.
* Type-checking results for a unit are not reused independently of bytecode: a
  unit hits the cache only when its key matches, so a hit implies its bytecode and
  interface are both valid.
* Nothing outside the project root, except objects imported from dependencies,
  which are hashed like local units.

## 8. Practical notes

* The cache is keyed by the target, so `larkin build --target native` after a
  `vm` build recompiles every unit once. Keep one target per cache directory when
  switching often, or accept the one-time recompile.
* The interface hash changes when a public signature changes, which is exactly
  when dependents must be rechecked. Changing only a body keeps dependents cached
  even though the unit's own bytecode is recompiled.
* `larkin check --verbose` uses the same cache lines, but only the front end runs;
  a unit that is unchanged can skip both checking and code generation.
