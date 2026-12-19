# Larkin Module Manager (`lmm`)

`lmm` is Larkin's package manager. It installs third-party Larkin packages into
a project-local environment (`.larkin-venv`), verifies and extracts `.lm`
package archives, and publishes packages to a registry. It ships with the
compiler and uses only the Python standard library, so there is nothing extra to
install.

The default registry is the GitHub repository
[`StarShadow114/larkin-packages`](https://github.com/StarShadow114/larkin-packages)
(branch `main`), which anyone can contribute to through a pull request; a local
directory or `file://` registry works offline and is used for tests.

## 1. Overview

A Larkin **package** is a ZIP archive with the `.lm` extension, similar in
spirit to a Python wheel:

* it contains a `larkin-package.json` manifest and the package's `.lk`/`.lki`
  sources under `src/`;
* it is declared in the consuming project's `project.yml` under `packages:`;
* it is installed into the project's `.larkin-venv/` directory and imported
  under its package name (`import mathx`, `import mathx::shapes`, …).

The package manager has two equivalent entry points:

```bash
lmm install                     # standalone command on PATH (bin/lmm)
larkin lmm install              # subcommand of the larkin launcher
python3 -m larkin.lmm install   # run the module directly
```

`larkin lmm ...` forwards its arguments to the same `lmm` command-line parser, so
every command and option on this page works with both spellings.

Automatic installation ties the package manager into the normal toolchain:
`larkin build`, `run`, `check`, `test`, `debug`, `lko` and `nestle` resolve
declared package imports, and the language server's project index resolves them
as well. A declared package that is missing (or installed at the wrong version)
triggers an `lmm` download/install automatically; a package that is already
installed with the required version and checksum needs no network access.

What `lmm` is not: it is not a system package manager, it does not install
anything outside the project, and its requirement language is deliberately small
(exact versions and `*`/`latest` only — see section 13).

## 2. Quick start

The walkthrough uses a package called `mathx`, authored in section 6: its root
module `mathx` exports `abs` and `twice`, and its `mathx::shapes` module exports
the `Shape` and `Circle` classes. A local directory registry keeps the example
fully offline; replace the `lmm.registry` value with the default GitHub registry
to use the public one.

**Step 1 — pack the package** (see section 6 for the source tree):

```bash
lmm pack path/to/mathx -o mathx-1.0.0.lm
```

**Step 2 — publish it to a local registry** (a directory with `index.json` and
`packages/<name>/<name>-<version>.lm`; `lmm publish` updates a local registry in
place):

```bash
lmm publish path/to/mathx --file mathx-1.0.0.lm \
    --registry file:///tmp/larkin-registry
```

**Step 3 — declare the package and use it** in a project. `project.yml`:

```yaml
name: demo
entry: src/main.lk
packages:
  mathx: "1.0.0"
lmm:
  registry: file:///tmp/larkin-registry
```

```larkin
// src/main.lk
import mathx
import mathx::shapes

fn main() -> Void {
    println(str(mathx::abs(-3)))       // 3
    println(str(mathx::twice(21)))     // 42
    let c = shapes::Circle(2)
    println(str(c.area()))             // 12
}
```

**Step 4 — install and run**:

```bash
lmm install          # fetch mathx into .larkin-venv
lmm list             # mathx 1.0.0
larkin run           # prints 3, 42 and 12
```

`lmm install` is optional here: `larkin run` would download and install `mathx`
automatically the first time. In a project that uses the default registry,
delete the `lmm:` section and declare `packages: { mathx: "1.0.0" }` (or use
`lmm add mathx@1.0.0`).

If `lmm` is not on `PATH`, use `./bin/lmm`, `larkin lmm ...` or
`python3 -m larkin.lmm ...`.

A real official extension package published in the registry is **`vas`**
(display name **VirtualASM**) 1.0.0 — embedded virtual assembly for Larkin
(assembler, virtual machine, interrupts, FakeOS boot demo). Add it with
`larkin lmm add vas@1.0.0` (or `packages: vas: "1.0.0"`), then `import vas` and
use `vas::assemble`, `vas::run`, `vas::exec`, `vas::runvasfile` and the other
`vas::` primitives.
The package is described in [vas/index.md](vas/index.md) and
[version/v0.2.4.md](version/v0.2.4.md) section 7.4. Its `.lm` archive packs the
`README.md` and the assembly crash course at `docs/ASM-PRIMER.md` (packages may
include `docs/*.md`; see section 5.1).

## 3. Package configuration in `project.yml`

Both sections live at the top level of the project's `project.yml`:

```yaml
packages:
  mathx: "1.0.0"
  textkit: {version: "2.0.0", registry: "file:///path/to/registry"}
lmm:
  registry: https://raw.githubusercontent.com/StarShadow114/larkin-packages/main
  venv: .larkin-venv
  timeout: 20
```

### 3.1 `packages`

`packages` is a mapping from package name to either a requirement string or a
mapping with `version` and an optional `registry`:

| Form | Meaning |
|---|---|
| `mathx: "1.0.0"` | Require the exact version `1.0.0`. |
| `mathx: "*"` or `mathx: latest` | Require the newest version listed in the registry. |
| `textkit: {version: "2.0.0", registry: "file:///path/to/registry"}` | Require `2.0.0` from a per-package registry, overriding the project registry. |
| `textkit: {registry: "..."}` | Omit `version`; the requirement defaults to `*`. |

Rules:

* A package name must match `[a-z][a-z0-9_]*` (it is also a valid module
  segment). A bad name is **E0603**.
* A requirement is an exact version (for example `1.0.0`) or `*`/`latest`.
  Anything else is **E0603**; a non-string requirement is **E0602**.
* A package name may not also appear under `dependencies`; declaring it in both
  places is **E0603**.
* The per-package mapping accepts only `version` and `registry`; an unknown key
  is a **W0601** warning.
* An empty or non-string `registry` is **E0603** / **E0602**.
* The order of entries does not matter. Dependencies declared by packages
  themselves are resolved transitively (section 8.3).

### 3.2 `lmm`

| Field | Type | Default | Meaning |
|---|---|---|---|
| `registry` | string (URL or directory) | `https://raw.githubusercontent.com/StarShadow114/larkin-packages/main` | Registry used to look up and download packages. |
| `venv` | path (string) | `.larkin-venv` | Environment directory, relative to the project root unless absolute. |
| `timeout` | number (seconds) | `20` | Network and lock-wait timeout; must be positive. |

A non-string `registry`/`venv` is **E0602**; an empty value, or a non-positive
`timeout`, is **E0603**. Unknown keys under `lmm` are **W0601** warnings.

### 3.3 Precedence of registry and environment settings

* **Registry**: a per-package `registry` in `packages` applies to that package;
  otherwise the registry comes from the command line (`--registry`), then the
  `LMM_REGISTRY` environment variable, then `lmm.registry` in `project.yml`,
  then the built-in default (raw GitHub).
* **Environment directory**: `--venv`, then `LMM_VENV`, then `lmm.venv`, then
  `.larkin-venv` under the project root.
* **Timeout**: `LMM_TIMEOUT`, then `lmm.timeout`, then `20` seconds.

`--project` / `-C` selects the project root; without it the current directory
(or the nearest directory containing `project.yml`, as with the other `larkin`
commands) is used. Command-line options apply to that invocation only and never
edit `project.yml`; only `lmm add` and `lmm remove` edit it.

## 4. Using packages in code

### 4.1 Import forms

A package is imported through its name as the first module-path segment. All
five import forms work with packages:

```larkin
import mathx                           // bind `mathx` (the package root module)
import mathx as m                      // bind the whole package root as `m`
import mathx::text                     // bind the module `text`
import { Shape } from mathx::shapes    // bind exported names
import * from mathx::shapes            // bind every exported name
from mathx::shapes import Circle       // the `from ... import` form
```

```larkin
import mathx
import mathx::text
import { Circle, Shape } from mathx::shapes

fn main() -> Void {
    println(str(mathx::abs(-3)))        // 3
    println(text::shout("hi"))          // hi!
    let s: Shape = Circle(2)
    println(str(s.area()))              // 12
}
```

A module inside a package must import its siblings by **full package path**:

```larkin
// mathx/src/text.lk
import mathx                            // the package root module `mathx`

export fn shout(s: Str) -> Str { s + "!" }
```

### 4.2 Module names, import resolution and scanning

Inside a package archive, `src/mod.lk` is the package root module (imported as
`<pkg>`), `src/foo.lk` is `<pkg>::foo`, `src/foo/bar.lk` is `<pkg>::foo::bar`,
and `src/foo/mod.lk` is `<pkg>::foo`.

Import resolution in the compiler:

* If the first path segment is the name of an installed package or a declared
  `dependencies` entry, the rest of the path is looked up inside that root
  (`mathx::shapes` → `.larkin-venv/packages/mathx/src/shapes.lk`).
* Otherwise the import is searched in the importing file's directory, then the
  project source root, then the project root, then the extra roots (test
  directories and the bundled `stdlib/`).

Declared packages are installed **before** module discovery runs, so a missing
package is reported as an **E12xx** diagnostic rather than as a cascade of
`E0502` import errors.

`.larkin-venv/` is not part of the project source tree: the LSP directory scan
skips it, `larkin fmt` skips it, and packages are not treated as project modules
for project-wide scanning. `.gitignore` in projects created by `larkin new`
includes `.larkin-venv/`; add the same line to existing projects.

## 5. The `.lm` package format

### 5.1 Archive layout

A `.lm` file is a ZIP archive with a fixed, minimal layout:

```text
mathx-1.0.0.lm
├── larkin-package.json     # manifest (required)
├── README.md               # optional
├── LICENSE                 # optional
├── docs/                   # optional documentation
│   └── ASM-PRIMER.md
└── src/
    ├── mod.lk              # package root module `mathx`
    ├── text.lk             # `mathx::text`
    └── shapes.lk           # `mathx::shapes`
```

* `src/**/*.lk` and `src/**/*.lki` are the package's sources; `.lki` companion
  headers work as in a normal project.
* Optional `README.md` and `LICENSE` files are allowed at the archive root for
  metadata, and optional Markdown documentation under `docs/*.md` (for example
  `docs/ASM-PRIMER.md` in the `vas` package) is allowed. These files are
  extracted with the package and are not importable modules.
* **No other entries are allowed.** An archive with an unexpected top-level
  file, a path outside `src/` or `docs/`, an absolute path, an entry containing
  `..`, a backslash, duplicate entries, a symlink or any other non-regular file
  is rejected with **E1203**.

### 5.2 Manifest (`larkin-package.json`)

The manifest is a single JSON object at the archive root:

```json
{
  "format": "larkin-lm",
  "format_version": 1,
  "name": "mathx",
  "version": "1.0.0",
  "description": "Small math helpers",
  "authors": ["Larkin Demo"],
  "larkin": "0.2.4",
  "dependencies": {},
  "files": [
    "README.md",
    "src/mod.lk",
    "src/shapes.lk",
    "src/text.lk"
  ]
}
```

| Field | Type | Required | Meaning |
|---|---|---|---|
| `format` | string | yes | Must be `"larkin-lm"`. |
| `format_version` | integer | yes | Must be `1` in this release. |
| `name` | string | yes | Package name, `[a-z][a-z0-9_]*`. |
| `version` | string | yes | Package version (section 5.3). |
| `description` | string | no | Free-form summary (default `""`). |
| `authors` | array of strings | no | Free-form author metadata (default `[]`). |
| `larkin` | string | no | Numeric Larkin version of the toolchain that packed the archive (for example `"0.2.4"`; default `""`). |
| `dependencies` | mapping | no | `name → requirement`; requirement is an exact version or `*`/`latest`. Default `{}`. |
| `files` | array of strings | yes | Every archive entry except `larkin-package.json`, sorted; it must match the archive contents exactly. |

A missing or malformed manifest, an unknown `format` or `format_version`, a bad
name/version, a dependency that is not an exact version or `*`/`latest`
(including a source dependency such as `{path: ...}` or `{git: ...}`), a
`files` list that does not match the archive, or an unexpected archive entry is
**E1203**.

### 5.3 Names, versions and requirements

* **Package names** match `[a-z][a-z0-9_]*`; names are lowercase and may contain
  digits and underscores after the first letter.
* **Versions** have the form `MAJOR[.MINOR[.PATCH]][-suffix][+build]`, for
  example `1`, `1.2`, `1.2.3`, `2.0.0-rc.1` or `1.0.0+build.5`.
* **Requirements** are either an exact version string or `*`/`latest`. A
  requirement of `*` or `latest` selects the highest version listed in the
  registry at install time, ordered numerically by its `MAJOR.MINOR.PATCH` core
  (prereleases sort before the corresponding release); it is not a range. An
  omitted requirement (`{}` or `{version: ""}`) means `*`.
* Transitive dependencies recorded in package manifests follow the same rule:
  exact version or `*`/`latest`. Requirements that conflict with each other are
  **E1204**; a dependency cycle between packages is **E1205**.
* To keep builds reproducible, pin exact versions in `project.yml`; with `*`
  the newest registry version may change between installs.

### 5.4 Validation, checksums and determinism

When packing, publishing or installing an archive, `lmm` checks:

1. the file is a readable ZIP archive of at most 64 MiB uncompressed and 4096
   entries, containing only regular files and directories;
2. `larkin-package.json` exists and passes the manifest rules above, and its
   `files` list matches the other archive entries exactly;
3. every archive entry is safe and allowed (no absolute paths, no `..`, no
   backslashes, no duplicate entries, no symlinks, no unexpected entries);
4. the name and version are valid, and every dependency requirement is exact or
   `*`/`latest`;
5. for registry downloads, the archive's SHA-256 matches the `sha256` recorded
   in `index.json` (a mismatch is **E1202**), and the manifest's name/version
   matches the index entry.

Packing is **deterministic**: entries are written in a fixed order with fixed
timestamps, so packing the same sources twice produces byte-identical `.lm`
files and therefore the same SHA-256. The checksum identifies the archive; it is
not a signature and does not authenticate the publisher.

## 6. Authoring and packing a package

### 6.1 Package source layout

A package is developed as an ordinary Larkin project. Its `project.yml` carries
the package metadata (`name`, `version`, `description`, `authors`) and lists the
package's own dependencies under `packages:`; the entry file is `src/mod.lk`.

```text
mathx/
├── project.yml
└── src/
    ├── mod.lk          # package root module: mathx
    ├── text.lk         # mathx::text
    └── shapes.lk       # mathx::shapes
```

`mathx/project.yml`:

```yaml
name: mathx
version: 1.0.0
description: Small math helpers
authors: ["Larkin Demo"]
entry: src/mod.lk
packages: {}            # dependencies of this package, if any
```

```larkin
// mathx/src/mod.lk
export fn abs(n: Int) -> Int {
    if n < 0 { -n } else { n }
}

export fn twice(n: Int) -> Int { n * 2 }
```

```larkin
// mathx/src/text.lk
import mathx

export fn shout(s: Str) -> Str { s + "!" }
```

```larkin
// mathx/src/shapes.lk
export class Shape {
    let name: Str

    fn init(name: Str) -> Void {
        self.name = name
    }

    fn area(self) -> Int { 0 }
}

export class Circle(Shape) {
    let radius: Int

    fn init(radius: Int) -> Void {
        super.init("circle")
        self.radius = radius
    }

    fn area(self) -> Int { 3 * self.radius * self.radius }
}
```

Things to know while authoring:

* Mark everything consumers should see with `export`. Imports inside the package
  use the full package path (`import mathx`, `import mathx::text`), never a
  relative or project-local path.
* `src/mod.lk` is required for a package: it is the module behind `import
  <pkg>`.
* The package's own `packages:` section is copied into the manifest's
  `dependencies` when packing. Declare only exact versions or `*` there.
* The package is a normal project: `larkin check`, `larkin run` and `larkin test`
  work on it directly, and its own declared packages are installed
  automatically while developing.

### 6.2 The `lmm pack` step

```bash
lmm pack mathx                      # writes mathx/dist/mathx-1.0.0.lm
lmm pack mathx -o dist/mathx.lm     # explicit output path
lmm pack                            # pack the project in the current directory
```

`lmm pack [path] [-o OUT]` reads `path` (default `.`), validates the metadata
and sources against section 5, and writes a deterministic `.lm` archive. Without
`-o`, the archive is written to `<project>/dist/<name>-<version>.lm`; if `-o`
names a directory (or ends with `/`), the same file name is placed there. Bad
metadata, unsafe files, a missing `src/*.lk`, unsupported `dependencies:` (use
`packages:` instead), an invalid requirement or an output path that cannot be
written are reported with **E1203**. Packing does not contact the registry, and
on success it prints `packed <path>`.

## 7. The registry

### 7.1 Repository layout

The default registry is the GitHub repository `StarShadow114/larkin-packages`,
branch `main`. Its raw base URL — the default `lmm.registry` — is:

```text
https://raw.githubusercontent.com/StarShadow114/larkin-packages/main
```

The repository layout is:

```text
larkin-packages/
├── index.json
└── packages/
    ├── mathx/
    │   └── mathx-1.0.0.lm
    └── textkit/
        └── textkit-2.0.0.lm
```

Every `.lm` lives at `packages/<name>/<name>-<version>.lm`, and every version is
listed in `index.json`. A registry is just those files: any static HTTP server,
GitHub raw URL, local directory or `file://` URL with this layout works. When
the registry is a GitHub raw base, lmm tries the GitHub Contents API first for
both `index.json` and `.lm` files: it serves the current repository content
immediately (so a package merged a moment ago is immediately discoverable and
the default registry works on networks where the raw host is unreliable). If
the API is rate-limited or unreachable, lmm falls back to the raw CDN, the
equivalent `https://github.com/<owner>/<repo>/raw/<branch>/…` URL and the
jsDelivr CDN URL.

### 7.2 `index.json`

```json
{
  "format": "larkin-index",
  "format_version": 1,
  "packages": {
    "mathx": {
      "description": "Small math helpers",
      "versions": {
        "1.0.0": {
          "file": "packages/mathx/mathx-1.0.0.lm",
          "sha256": "9f2c…e41a",
          "dependencies": {},
          "authors": ["Larkin Demo"],
          "larkin": "0.2.4"
        }
      }
    }
  }
}
```

* `format` must be `"larkin-index"` and `format_version` must be `1`.
* `packages.<name>.versions.<version>` has:
  * `file` — a safe relative path of the archive (by convention
    `packages/<name>/<name>-<version>.lm`);
  * `sha256` — **required**: the full 64-character hex SHA-256 of the `.lm` file
    (abbreviated in the example above). A missing or malformed digest is
    **E1202** when the package is fetched;
  * `dependencies` — the dependency mapping from the package manifest (default
    `{}`);
  * optional `description`, `authors` and `larkin` metadata, which `lmm publish`
    records from the manifest.
* `packages.<name>.description` is the optional package summary shown by
  `lmm search` and `lmm info`.
* A missing, unreadable, malformed or wrong-format `index.json` is **E1202**.
  A version listed in `index.json` whose `.lm` is missing is also **E1202**.

### 7.3 Publishing with `lmm publish`

```bash
lmm publish mathx --dry-run
lmm publish mathx -m "add mathx 1.0.0" --token "$GITHUB_TOKEN"
lmm publish mathx --file dist/mathx-1.0.0.lm
lmm publish mathx --registry https://raw.githubusercontent.com/StarShadow114/larkin-packages/main
```

`lmm publish [path]` publishes the package at `path` — a project directory, or
a `.lm` file directly — to the registry. It packs the project (or uses a
prebuilt archive given with `--file pkg.lm`), validates it, computes its SHA-256
and adds the version to the registry index (`dependencies` come from the
manifest). Publishing a version that already exists is refused unless `--force`
is given. With `--dry-run` it validates and reports what would be published
without uploading anything.

For the GitHub registry, `lmm publish` uses the GitHub API and a token supplied
with `--token TOKEN` (or the `GITHUB_TOKEN` / `GH_TOKEN` environment variable):
it forks the registry repository if needed, fast-forwards the fork's base branch
to upstream, creates a unique branch, commits the `.lm` file and an `index.json`
built from the current upstream index, and opens a pull request with the message
from `-m`. The unique branch name lets a retried publish avoid stale branches,
and reading the fresh index prevents one publish from dropping another package.
The package is not available to other users until a maintainer reviews and
merges that pull request. `--registry URL` selects a different registry; a local
directory or `file://` registry is updated in place (no token or network
needed).

### 7.4 Manual pull-request workflow

`lmm publish` is a convenience; the registry is plain files, so anyone can
contribute with a normal pull request:

1. Fork `StarShadow114/larkin-packages` and create a branch.
2. Pack the package (`lmm pack`) and copy the archive to
   `packages/<name>/<name>-<version>.lm`.
3. Add or update the entry under `packages.<name>.versions.<version>` in
   `index.json`: `file`, `sha256` and `dependencies`; optionally add
   `description`, `authors` and `larkin` at package level. Compute the digest
   with any SHA-256 tool, for example:

   ```bash
   sha256sum packages/mathx/mathx-1.0.0.lm
   ```

4. Add the same `.lm` and `index.json` changes in one pull request. If you also
   include the package's README, LICENSE or `docs/*.md` documentation in the
   archive, they are extracted with the package and visible to `lmm` users as
   archive metadata (for example `docs/ASM-PRIMER.md` in `vas`).

Maintainers review the PR and merge it; after the merge the raw URL
`https://raw.githubusercontent.com/StarShadow114/larkin-packages/main/…` serves
the new files, and `lmm install` / `lmm add` see the new version. Existing
versions must keep the same archive: replacing a published `<name>-<version>.lm`
changes its SHA-256 and breaks projects that pinned it.

### 7.5 Local registries

A local registry is a directory laid out like section 7.1. Point at it with a
plain path or a `file://` URL (`project.yml`):

```yaml
packages:
  mathx: "1.0.0"
  textkit: {version: "2.0.0", registry: "file:///path/to/registry"}
lmm:
  registry: file:///tmp/larkin-registry
```

```bash
lmm install --registry file:///tmp/larkin-registry
LMM_REGISTRY=file:///tmp/larkin-registry lmm install
```

Local registries need no network and are the recommended way to test packages
or build offline; they support the same index format, checksums, dependency
rules and errors as the GitHub registry.

## 8. The `.larkin-venv` directory

### 8.1 Layout

Packages are installed per project, into the environment directory (by default
`.larkin-venv/` in the project root):

```text
.larkin-venv/
├── packages/
│   ├── mathx/
│   │   ├── larkin-package.json
│   │   └── src/
│   │       ├── mod.lk
│   │       ├── shapes.lk
│   │       └── text.lk
│   └── textkit/
│       └── ...
├── cache/
│   ├── mathx-1.0.0.lm
│   └── textkit-2.0.0.lm
├── packages.json
└── lock
```

* `packages/<name>/` — the extracted contents of the `.lm` archive (manifest and
  `src/`); this is what imports resolve against.
* `cache/` — downloaded `.lm` archives, kept so repeated installs and offline use
  do not download them again.
* `packages.json` — the installed state (section 8.2).
* `lock` — the environment lock file serialising concurrent installs.

The environment is disposable: deleting `.larkin-venv/` is safe, and the next
install (or the next build/check/run of a project that declares packages)
recreates it.

### 8.2 The state file (`packages.json`)

```json
{
  "format": "larkin-venv",
  "format_version": 1,
  "packages": {
    "mathx": {
      "version": "1.0.0",
      "sha256": "9f2c…e41a",
      "source": "https://raw.githubusercontent.com/StarShadow114/larkin-packages/main",
      "dependencies": {}
    }
  }
}
```

`format` is `"larkin-venv"` and `format_version` is `1`. Each installed package
records its exact resolved `version`, the archive `sha256`, the `source`
registry it was fetched from (registry URL or directory), and the
`dependencies` from its manifest. `lmm list` reads this file; a matching version
and checksum is what lets the toolchain skip downloading a package. A corrupted
`packages.json` is reported as **E1206**.

### 8.3 Installing, pruning and offline use

`lmm install` synchronises the environment with `project.yml`:

1. read `packages:` (and the project's `lmm`/CLI/env overrides);
2. resolve each requirement to an exact version:
   * an exact version picks that version;
   * `*`/`latest` picks the newest version listed in the registry;
3. resolve dependencies transitively from the manifests; conflicting
   requirements are **E1204**, dependency cycles are **E1205**;
4. for each resolved package: if the same version and checksum is already
   installed and valid, keep it; otherwise fetch the archive (from `cache/` or
   the registry), verify its SHA-256, validate it and extract it to
   `packages/<name>/`;
5. write `packages.json` and **prune** packages in `packages/<name>/` that are
   no longer required by the project or by another installed package.

If you need to work without a network, keep the archives in `cache/` (or use a
local registry). An install where every required package is already cached or
already installed does not need to reach the network. A download or checksum
failure is **E1202**, a missing package/version is **E1201**, an invalid archive
is **E1203**, and a filesystem/lock failure is **E1206**.

`.larkin-venv/` should not be committed: `.gitignore` in new projects includes
`.larkin-venv/`, and `larkin fmt` skips it.

### 8.4 Locking and failures

Concurrent installs — including automatic installs triggered by two builds or by
an editor — coordinate through `.larkin-venv/lock`. A process that cannot take
the lock within the configured timeout (`lmm.timeout`, default 20 seconds) fails
with **E1206**, whose message names the path and the reason. A failed install
leaves the project's own files untouched; the environment is left consistent so
the next attempt can retry.

Error codes raised while installing are reported as ordinary diagnostics, in the
language selected by `--lang`/`project.yml`/`LARKIN_LANG`, with the same
explanations and help text as the rest of the compiler (section 12).

## 9. Automatic installation and the LSP

You normally do not need to run `lmm install` by hand. The following commands
resolve declared package imports, and a missing or wrong-version declared package
triggers a download/install automatically before compilation starts:

* `larkin build`, `larkin run`, `larkin check`, `larkin test`;
* `larkin debug`, `larkin lko`, `larkin nestle`.

If an automatic install fails, the command reports the `E12xx` diagnostic and
stops before import errors could cascade. A package that is already installed
with the required version and checksum is reused without any network access.

The language server's project index also ensures declared packages through the
same automatic installation path, then scans the installed package sources as
module namespaces (`mathx` from `src/mod.lk`, `mathx::shapes` from
`src/shapes.lk`, …). Package imports therefore take part in cross-file
diagnostics and module-qualified completion (`mathx::`, `alias::`). The server's
own directory scan skips hidden directories such as `.larkin-venv/`; package
modules come from the environment, not from the project source scan. If
installing a package fails while the editor is running, the package modules are
simply absent and unresolved imports are reported as usual.

## 10. Command reference

### 10.1 Global options

These options are accepted alongside the commands below:

| Option | Meaning |
|---|---|
| `--project PATH`, `-C PATH` | Project root to operate on (default: the current directory; the nearest enclosing `project.yml` is found automatically). |
| `--registry URL` | Registry to use for this invocation; overrides `LMM_REGISTRY` and `lmm.registry`, and is overridden by a per-package `registry`. A plain relative path is resolved against the current directory. |
| `--venv PATH` | Environment directory for this invocation; overrides `LMM_VENV` and `lmm.venv`. A relative path is resolved against the current directory. |
| `--lang en\|zh` | Language of diagnostics printed by `lmm`. |
| `--color auto\|always\|never` | ANSI colour policy for diagnostics (`NO_COLOR` also disables colour). |
| `--json` | Print machine-readable JSON output instead of human-readable text (`install`, `add`, `remove`, `list`, `search`, `info`, `pack`, `publish`). |
| `--token TOKEN` | GitHub API token used by `lmm publish` (defaults to the `GITHUB_TOKEN` / `GH_TOKEN` environment variable). |
| `--version` | Print the `lmm` version and exit. |
| `--help` | Print usage for `lmm` or for one command (`lmm add --help`). |

Options apply to that invocation only. Configuration changes to `project.yml`
are made only by `lmm add` and `lmm remove` (and `lmm add --registry` records
the registry in the new entry when it differs from the project's default); the
other commands leave the project file untouched.

Exit status: `0` on success, `1` when a diagnostic is reported or the operation
fails, `2` for usage errors (unknown options, and a malformed name or version
requirement passed to `lmm add`). Diagnostics are printed to standard error in
the usual `error[E12xx]: …` format.

### 10.2 Standalone `lmm` and `larkin lmm`

```bash
lmm <command> [arguments] [options]
bin/lmm <command> [arguments] [options]
python3 -m larkin.lmm <command> [arguments] [options]
larkin lmm <command> [arguments] [options]
```

All four forms run the same command-line parser. `larkin lmm` forwards
everything after `lmm` unchanged, and also honours `larkin`'s `--lang` and
`--color` before the command.

### 10.3 `lmm install`

```bash
lmm install [--project PATH] [--registry URL] [--venv PATH]
```

Synchronises `.larkin-venv` with the project's `packages:` and the packages'
transitive dependencies: installs missing or mismatched packages, keeps
matching ones, and prunes packages that are no longer required (nothing is
pruned when the install itself fails). Updates `packages.json`. Exits non-zero
with an `E12xx` diagnostic on failure.

Human output prints `installed <name> <version>` for each freshly installed or
changed package, followed by `pruned <name> <version>` for each removed package;
`all packages are up to date` is printed only when nothing was installed and
nothing was pruned. `--json` returns the installed list, the pruned list and the
full package map:

```json
{
  "installed": [{"name": "mathx", "version": "1.0.0"}],
  "pruned": [{"name": "oldpkg", "version": "0.9.0"}],
  "packages": {
    "mathx": {
      "version": "1.0.0",
      "sha256": "…",
      "path": "…/.larkin-venv/packages/mathx",
      "source": "…",
      "dependencies": {}
    }
  }
}
```

This is the command to run after editing `packages:` by hand, and the same
install operation runs automatically before builds (auto-install ensures the
declared set; explicit `lmm install` and `lmm remove` also prune).

### 10.4 `lmm add`

```bash
lmm add <name>[@version] [--registry URL]
```

Adds or updates the package in the project's `packages:` section and installs
it. `mathx` means the requirement `*`; `mathx@1.0.0` pins the exact version.
`--registry` selects the registry used for this command; when it differs from
the project's default registry, the new entry records it as its per-package
`registry`. The command prints `added <name> <requirement>` and the freshly
installed packages. A malformed name or requirement exits with status `2`; a
package or version that is not in the registry reports **E1201** and exits `1`.

### 10.5 `lmm remove` / `rm` / `uninstall`

```bash
lmm remove <name>
lmm rm <name>
lmm uninstall <name>
```

Removes the package from `project.yml` `packages:`, then syncs the environment
and prunes the package plus any dependency no longer needed by a declared
package (transitively). The command prints `removed <name>`; removing a package
that is not declared in `project.yml` is an error (exit `1`). The three
spellings are aliases.

### 10.6 `lmm list`

```bash
lmm list
```

Lists the packages currently installed in `.larkin-venv` (from
`packages.json`), one `name version` per line, sorted by name; with nothing
installed it prints `no packages installed`. `--json` prints `{"packages":
{...}}` with version, sha256, path, source and dependencies for each package.
It is a **local** command: it does not contact the registry and makes no network
requests, so it works offline and can run outside a project (using the default
environment path). Use `lmm search` / `lmm info` for registry queries.

### 10.7 `lmm search` and `lmm info`

```bash
lmm search [query]
lmm info <name>[@version]
```

* `lmm search [query]` lists packages in the registry index whose name or
  description contains the query (or all packages when no query is given),
  printing `name latest` and the description. `--json` returns the registry and
  a `packages` list with name, description, all versions and the latest version.
* `lmm info mathx` prints the package `name`, `description`, `latest`,
  `versions`, the selected version and its `dependencies`; `lmm info
  mathx@1.0.0` focuses on that version. `--json` returns the same data as an
  object.

Both query the configured registry and report **E1202** when the registry or
index cannot be read, and **E1201** when an `info` target (or requested version)
does not exist.

### 10.8 `lmm pack`

```bash
lmm pack [path] [-o OUT]
```

Packs the package project at `path` (default `.`) into a deterministic `.lm`
archive. Without `-o`, the archive is written to
`<project>/dist/<name>-<version>.lm`; `-o OUT` names a file, or a directory (or
a path ending in `/`) in which `<name>-<version>.lm` is created. Validates
metadata, archive entries and dependency requirements (**E1203**). Does not
contact the registry. On success it prints `packed <path>`; `--json` prints
`{"packed": "<path>"}`.

### 10.9 `lmm publish`

```bash
lmm publish [path] [--file PKG.lm] [--dry-run] [--force] [--token TOKEN] [--registry URL] [-m MESSAGE]
```

Publishes the package at `path` — a project directory, or a `.lm` file directly
— or the prebuilt archive given with `--file`: validates it, computes its
SHA-256, adds its entry in `index.json`, and uploads the `.lm` and updated
index. For the GitHub registry this uses the GitHub API with `--token` (or
`GITHUB_TOKEN` / `GH_TOKEN`) to fork, branch, commit and open a pull request;
the PR message comes from `-m`. `--dry-run` performs validation and prints
`dry-run: would publish <name>@<version> to <target>` without uploading.
`--force` allows overwriting an already-published version. A local
directory/`file://` registry is updated in place and prints `published
<name>@<version> to <target>`; the GitHub path prints `published
<name>@<version>` followed by the pull-request URL. Failures are reported as
**E1203** (invalid archive), **E1202** (registry/network/index) or **E1206**
(local write failure).

## 11. Environment variables

| Variable | Effect |
|---|---|
| `LMM_REGISTRY` | Registry URL or directory; used when neither a per-package `registry` nor `--registry` is given. |
| `LMM_VENV` | Environment directory; used when `--venv` is not given. |
| `LMM_TIMEOUT` | Network and lock-wait timeout in seconds; overrides `lmm.timeout`. |
| `GITHUB_TOKEN`, `GH_TOKEN` | GitHub API token for `lmm publish` when `--token` is not given. |
| `LARKIN_LANG` | Diagnostic language, as for the other `larkin` tools (`--lang` and `project.yml` take precedence). |
| `NO_COLOR` | Disables ANSI colour in diagnostics. |

## 12. Error codes

Package management adds six codes; the catalog grows from 133 to 139. They are
listed with triggers and fixes in [error-codes.md](error-codes.md):

| Code | Meaning | Typical cause |
|---|---|---|
| `E1201` | Package or version not found | Requirement names a version missing from the registry, or a misspelled package name. |
| `E1202` | Cannot fetch the registry or package | Network/HTTP failure, invalid `index.json`, missing archive, SHA-256 mismatch. |
| `E1203` | Invalid `.lm` archive or manifest, or publish conflict | Corrupt ZIP, bad manifest/name/version/format, unsafe archive entry, unsupported dependency in a manifest, a package project that cannot be packed (no `src/*.lk`, `dependencies:` path/git entries, unwritable output), or publishing a version that is already published without `--force`. |
| `E1204` | Conflicting requirements | Two dependents require different versions of the same package. |
| `E1205` | Circular package dependency | Packages depend on each other in a cycle. |
| `E1206` | Cannot update `.larkin-venv`/lock/filesystem | Unwritable environment, lock timeout, failed cache/state write or corrupted `packages.json`. |

Example symptoms and fixes:

```yaml
packages:
  mathx: "9.9.9"    # E1201: version 9.9.9 is not in the registry
```

```yaml
packages:
  mathx: "1.0.0"    # fixed: pin a version that exists (check with `lmm info mathx`)
```

```bash
lmm install --registry file:///tmp/does-not-exist    # E1202: unreachable or invalid registry
```

```bash
lmm install --registry file:///tmp/larkin-registry   # fixed: valid index.json and packages/
```

A hand-built archive with an unsafe entry or a malformed manifest fails during
packing with **E1203**; publishing a version that already exists fails with the
same code unless `--force` is given:

```text
$ lmm pack ../broken-package
error[E1203]: Cannot use package `../broken-package`: ... unsafe entry ...
```

```bash
lmm pack path/to/mathx -o mathx-1.0.0.lm    # fixed: pack again from a clean source tree
```

`E1204`, `E1205` and `E1206` are diagnosed during resolution and installation:
align conflicting requirements, break dependency cycles, or make the environment
writable / retry after a lock timeout.

## 13. Limitations

* **Not a system package manager.** Packages are installed per project into
  `.larkin-venv/`; there is no global/user package store and no installation
  outside the project.
* **Small requirement language.** Requirements are exact versions or
  `*`/`latest`. There are no semver ranges (`^1.2`, `>=1.0`), no prerelease
  selection rules beyond the registry listing, and no back-tracking solver;
  conflicts are reported (`E1204`), not resolved.
* **Plain-index registry.** `index.json` is trusted as published; SHA-256
  detects corruption and mismatches, but it is not a signature and does not
  prove who published an archive. Publishing to the GitHub registry requires a
  GitHub token with API access, and a maintainer merges the pull request.
* **No source dependencies inside packages.** A `.lm` manifest may declare only
  registry packages with exact/`*` requirements; `{path: ...}` or `{git: ...}`
  dependencies in a manifest are unsupported (**E1203**). The project-level
  `dependencies:` section is separate and unaffected.
* **No transitive LSP navigation.** The language server resolves package imports
  and completes package exports, but hover and definition remain file-local
  (cross-module jumps are not implemented).
* **Environment is disposable, not locked by a separate lockfile.** The
  resolved versions and checksums are recorded in `.larkin-venv/packages.json`;
  pin exact versions in `project.yml` for reproducible builds.
* **Offline installs need the archives.** Without network access, either use a
  local `file://` registry or keep the required `.lm` files in the
  environment's `cache/`.

## 14. See also

* [Project configuration](project-config.md) — `packages:`, `lmm:` and the rest
  of `project.yml`.
* [Modules and imports](modules.md) — package namespaces, import forms and class
  exports/imports.
* [Command-line interface](cli.md) — `larkin lmm` and the other subcommands.
* [Error-code reference](error-codes.md) — E1201–E1206 in full.
* [What's new in v0.2.4](version/v0.2.4.md) — the Snapshot 2 release notes.
* [Documentation contents](content.md) — the full map of the documentation.
