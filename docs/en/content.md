# Documentation Contents

A map of the Larkin documentation. Every page exists in English and Chinese;
use the links below to jump straight to the page you need. Release notes for
each version live under `version/`, and the VirtualASM documentation lives
under `vas/`.

## 1. Start here

| Page | What it covers |
|---|---|
| [Language specification](specification.md) | Normative ISO/IEC-style specification of the language, toolchain and runtime |
| [Getting started](getting-started.md) | Installation, the first program, build/run/check in five minutes |
| [Command-line interface](cli.md) | Every subcommand, flag, exit code and environment variable |
| [Project configuration](project-config.md) | `project.yml`, header definitions (`#let`, `.lki`), `cfg()`, `packages` and `lmm` |
| [Larkin Module Manager (`lmm`)](lmm.md) | `.lm` packages, registries, `.larkin-venv`, automatic installation, publishing |
| [Frequently asked questions](faq.md) | Common errors, design rationale, phase-2 notes and limitations |
| [What's new in v0.2](version/v0.2.md) | try/except/finally, with, class, Long, pointers, stdlib, macros, LSP and ELF |
| [What's new in v0.2.1](version/v0.2.1.md) | The `believe` block and the source-level debugger |
| [What's new in v0.2.2](version/v0.2.2.md) | input, Python bridge, LKO/Nestle/FlowerLarkin, AST and stdlib expansion, Python network servers |
| [What's new in v0.2.3](version/v0.2.3.md) | Word operators, do/until loops, guard, defer, `is`/`as?`, destructuring, tuple fields, early-exit `finally` |
| [What's new in v0.2.5](version/v0.2.5.md) | Cross-module LSP navigation, workspace symbols, import completion, dependency scanning, the `.lkc`/`.config.lks` config DSL, 0.2.4 editor wrap-up, `std::yml` and a large `std::network` extension (Snapshot 1) |
| [What's new in v0.2.4](version/v0.2.4.md) | LSP project awareness and cross-file diagnostics (Snapshot 1); packages, `lmm` and cross-module classes (Snapshot 2); static class calls, `team`, `together`/`share`, VirtualASM (`vas`) and E2021–E2024 (PreRelease 1); version bump and complete LazyVim comment highlighting (PreRelease 2) |

## 2. Learn the language

| Page | What it covers |
|---|---|
| [Language reference](language-reference.md) | Syntax, expressions, patterns, builtins, module-level bindings and `lazy` |
| [The type system](type-system.md) | Types, optionals, casts, traits, type subcategories (`Int::Signed`, `Foo::Bar`) |
| [Generics and monomorphisation](generics.md) | Generic functions, structs, enums, traits, generic `impl` blocks and methods |
| [Brackets: arrays, indexing, slices and generics](brackets.md) | The `[ ]` triple meaning and its disambiguation rules |
| [Modules and imports](modules.md) | Five import forms, `.`/`::` equivalence, directory modules, cycles, `.lki` headers |

## 3. Build and debug

| Page | What it covers |
|---|---|
| [Diagnostics](diagnostics.md) | Diagnostic format, colours, explanations, related locations, runtime stack traces |
| [Diagnostic code reference](error-codes.md) | All 155 error, warning and runtime codes, with triggers and fixes |
| [Standard library](stdlib.md) | API reference for `std::io`, os, sys, json, yml, base64, ast, network, crawler, py, time, random, path, hash, isyu, thread, future and sched |
| [VirtualASM (`vas`)](vas/index.md) | Embedded virtual assembly and FakeOS: purpose, install, [instructions](vas/instructions.md), [API](vas/api.md), [interrupts](vas/interrupts.md), [errors](vas/errors.md), [FakeOS](vas/fakeos.md) and [primer](vas/primer.md) plus the [VC784 adaptation](vas/adaptation.md) |
| [Incremental builds](incremental-build.md) | Cache keys, manifests, locks, hit/miss reporting and corruption recovery |
| [AOT / VM opcode coverage](aot-coverage.md) | Generated parity report: one ISA declaration, AOT gap computed from source |

## 4. Phase 2 quick links

* v0.2.5 changes → [v0.2.5.md](version/v0.2.5.md)
* v0.2.4 changes → [v0.2.4.md](version/v0.2.4.md)
* Package manager guide → [lmm.md](lmm.md)
* VirtualASM guide → [vas/index.md](vas/index.md)
* v0.2.3 changes → [v0.2.3.md](version/v0.2.3.md)
* v0.2.2 changes → [v0.2.2.md](version/v0.2.2.md)
* v0.2.1 changes → [v0.2.1.md](version/v0.2.1.md)
* Standard library API → [stdlib.md](stdlib.md)
* All v0.2 language features → [v0.2.md](version/v0.2.md)
* Header definitions and reserved keys → [project-config.md](project-config.md#11-header-definitions-let)
* Type subcategories → [type-system.md](type-system.md#11-type-subcategories)
* Import forms and directory modules → [modules.md](modules.md#9-import-forms-directory-modules-and-headers)
* Module-level bindings and `lazy` → [language-reference.md](language-reference.md#12-module-level-bindings-and-lazy)

## 5. Other resources

* [README](../../README.md) — project overview, quick start, feature list.
* [ARCHITECTURE](../ARCHITECTURE.md) — compiler pipeline, AST annotations, bytecode ISA, module graph, error-code catalog.
* [PROJECT_LOG](../../PROJECT_LOG.md) — maintenance record by phase.
* `examples/` — 17 runnable example projects, one per feature area, plus `syntax-all` and `network-all` conformance tests.
* `tests/` — unit, CLI integration, incremental, concurrency and bilingual diagnostic snapshot suites.

## 6. Reading order suggestions

* **New to Larkin:** [Language specification](specification.md) → [Getting started](getting-started.md) → [Language reference](language-reference.md) → [examples/hello](../../examples/hello/src/main.lk).
* **Coming from another language:** [Language reference](language-reference.md) → [Type system](type-system.md) → [Generics](generics.md).
* **Integrating the toolchain:** [CLI](cli.md) → [Project configuration](project-config.md) → [Incremental builds](incremental-build.md).
* **Compiler contributors:** [Language specification](specification.md) → [ARCHITECTURE](../ARCHITECTURE.md) → [Diagnostics](diagnostics.md) → [Diagnostic code reference](error-codes.md).
