# VirtualASM ↔ VC784 adaptation agreement

> **Adaptation statement: VirtualASM (`vas` 1.0.0 and 1.0.1) adapts `vc784 >= 1.0.2`.**
> The protocol is `VC784-ADAPT-001` r1p0 (proposed by the VirtualCPU-VC784
> maintainer, confirmed by the VirtualASM maintainer). This page is the VAS-side
> record of the adaptation relationship; normative mapping semantics belong to
> the VC784 maintainer's TRM and Appendix A, not to this page.

| | |
|---|---|
| Protocol | `VC784-ADAPT-001` r1p0 (confirmed) |
| Adaptation floor | `vc784 >= 1.0.2` |
| VC784 product name | VirtualCPU-VC784 |
| VC784 maintainer | StarShadow114 |
| lmm package name | `vc784` (independent third-party package) |
| Normative sources | [TRM](https://github.com/StarShadow114/larkin-packages/blob/main/packages/vc784/vc784-1.0.2.lm), [Appendix A](https://github.com/StarShadow114/larkin-packages/blob/main/packages/vc784/vc784-1.0.2.lm), extracted as `.larkin-venv/packages/vc784/docs/TRM.md` and `docs/APPENDIX_VAS.md` |
| VAS-side spec section | [VASM_SPEC.md, "Bridge agreement with VC784"](../../../VASM_SPEC.md) |
| Interop check | `ci/bridge-interop.py` + `ci/bridge-interop.lk` |

## 1. Adaptation statement and version floor

The VAS-side adaptation statement is `适配 vc784 >= 1.0.2` (VirtualASM adapts
`vc784` from 1.0.2 onward); pinning to `1.0.2` is equally valid. Both published
`vas` versions (1.0.0 and 1.0.1) carry this floor. A bare
"adapts VC784" statement without a version floor is not used. The VAS package
README and [VASM_SPEC.md](../../../VASM_SPEC.md) carry the same floor.

`vc784` is an **independent third-party package** maintained by StarShadow114
under the product name VirtualCPU-VC784; its TRM is the entry point for its
architectural programmers' model. VAS does **not** declare a dependency on
`vc784` in `project.yml`, `larkin-package.json` or any release note, because
`vc784` 1.0.2 already declares `vas: "1.0.0"`: a reverse dependency would
create a cycle. The version floor therefore lives in the adaptation statement
itself, not in a `packages:` entry (clause 2.2).

The adaptation statement is published in the lmm registry as `vas` 1.0.1
(a compatible refresh of 1.0.0: packed README with this floor plus the
`vas::runvasfile` addition; no change to `StepResult` or any bridge
primitive). `vc784` 1.0.2 still pins `vas: "1.0.0"`, so the interop check
installs 1.0.0 while `larkin lmm info vas` lists both versions.

When VAS releases a new version without changing bridge-related content, the
floor stays at `1.0.2` (clause 2.3). After a new `vc784` revision, a later VAS
adaptation statement may raise the floor, but `1.0.2` remains adapted for at
least one VAS version (clause 2.4).

## 2. Interface contract: division of responsibilities

The state mapping in Appendix A.3/A.4 (`r0..r15 ↔ X0..X15`, `pc*4 ↔ PC`,
`sp*8 ↔ SP`, `privileged ↔ EL`, `steps ↔ ticks`, `mem[0x100+v] ↔ vectors[v]`)
and the address conventions are the **single valid convention**, defined and
adjudicated by the VC784 maintainer. VAS neither extends, renames nor
reinterprets them; new mappings go through clause 7. This page intentionally
cites the mapping rather than reproducing its tables.

VAS is responsible for:

* keeping the `StepResult` fields (`halted`, `pc`, `steps`, `privileged`,
  `interrupts_enabled`) semantically unchanged, so `observe_vas(bridge, steps,
  halted, interrupts_enabled)` can receive them unambiguously;
* keeping the signatures of the `vas::` primitives called by the bridge stable
  (`reg_read`, `reg_write`, `get_pc`, `set_pc`, `get_sp`, `set_sp`,
  `is_privileged`, `set_privileged`, `step`, `mem_read`,
  `set_interrupt_handler`, `memory_size` and the execution entry points);
* not adding `VASM2xx` codes that conflict with `ST_*` without a registered
  mapping (clause 4).

Acceptance is the Appendix A.8 conformance table, executed as the CI interop
check in [§5](#5-ci-interop-check); see also the [API reference](api.md).

## 3. Cross-document references

VAS-side pages that mention VC784 link to the TRM and Appendix A, and never
copy register summaries, encoding tables or errata (principle 3). The
[VASM_SPEC.md](../../../VASM_SPEC.md) section "Bridge agreement with VC784"
holds the reference plus a one-sentence responsibility statement. The [VAS
package README](../../../README.md) adaptation statement gives the package name
`vc784`, the product name VirtualCPU-VC784 and the TRM entry point. The VC784
side references the VAS README and `VASM_SPEC.md` symmetrically.

If two sources disagree on a mapping value, Appendix A wins and triggers a
protocol revision. Precedence: **Appendix A (normative) > protocol clauses >
descriptive README text**. Adding the reference to this protocol in
`VASM_SPEC.md` is the confirmation that makes `VC784-ADAPT-001` effective
(clause 4.4).

## 4. Status-code alignment

The `VASM2xx` ↔ `ST_*` registration table is maintained by the VC784
maintainer in clause 4 of `VC784-ADAPT-001`, with the status codes defined in
TRM 6.3. VAS cites that table as the single source: the "registered" rows are
`VASM203`, `VASM205`, `VASM206`, `VASM207`, `VASM209`, `VASM210` and
`VASM211`; the rows awaiting joint confirmation (`VASM204`, `VASM201` /
`VASM202` / `VASM212`) are not part of the consistency assertions. New
mappings are registered jointly by both maintainers as the protocol is
revised; unregistered codes are treated as `ST_FAULT` or `ST_UNDEFINED` on the
VC784 side and recorded in its errata.

The [error reference](errors.md) points here rather than repeating the table.
The CI interop check covers every registered row by triggering and catching
the corresponding catchable Larkin error (clause 4 acceptance).

## 5. CI interop check

`ci/bridge-interop.py` is the VAS-side bridge interop task (clause 5.1):

1. installs the adaptation floor `vc784@1.0.2` with `larkin lmm add`, which
   installs `vas` 1.0.0 automatically;
2. reads the expected values from the installed `docs/APPENDIX_VAS.md` §A.8
   table and the §A.6 typical usage line — the VAS side never hard-codes or
   edits expectations (clause 5.2);
3. runs `ci/bridge-interop.lk`, covering §A.8 and the registered status codes;
4. asserts `X2=13 halted=true ticks=4`-style baseline values and every
   registered row, then prints `bridge interop passed (vc784 >= 1.0.2, ...)`.

The task is wired into [.github/workflows/ci.yml](../../../.github/workflows/ci.yml)
and `ci/run-tests.sh`. A failure blocks the release and starts the clause 7
negotiation; relaxing the assertions is not an allowed fix (clause 5.3). The
VC784 side keeps its symmetric regression against `vas` 1.0.0.

## 6. Attribution and package independence

VirtualCPU-VC784 is maintained by StarShadow114; its lmm package name is
`vc784` and its TRM is the normative entry point. VAS does not merge `vc784`
source, docs or interfaces into the `vas` package, the Larkin `stdlib`, or the
`vas::` namespace. The correct wording is **"VAS and VC784 interoperate
through the bridge layer"**; describing VC784 as part of VAS, a submodule or a
built-in backend is wrong (clause 6.3). Both sides are hosts: VC784 depends on
the VAS architectural register bank, and VAS gains a CPU-side programmers'
model in return (principle 1).

## 7. Breaking-change process (contribution and release policy)

This section is the VAS contribution/release policy required by acceptance
item A8.

1. VAS shall not change the instruction set, register model, `vas::` public
   API signatures or `StepResult` field semantics in a way that breaks the
   VC784 bridge without prior negotiation (clause 7.1).
2. Before publishing a breaking `vas` version, notify the VC784 maintainer by
   issue or PR, naming the affected Appendix A entries; agree the mapping
   adjustment and clause 4 table update; allow **at least one VC784 release
   cycle** as compatibility window (e.g. 1.0.3); then update the new `vas`
   version and the corresponding `vc784` adaptation statements together
   (clause 7.2).
3. A breaking version published without this flow may be marked "not adapted"
   in the VC784 TRM errata, while the bridge keeps supporting the old version
   (clause 7.3).
4. The reverse is symmetric: Appendix A mapping changes by the VC784 side also
   require advance notice and a compatibility window (clause 7.4).

## 8. Acceptance checklist

| Item | Where it is satisfied |
|---|---|
| A1 `vc784 >= 1.0.2` floor | §1, VAS README, [VASM_SPEC.md](../../../VASM_SPEC.md) |
| A2 Appendix A is the only mapping source | §2, §3 |
| A3 `VASM_SPEC.md` bridge section | §3 |
| A4 TRM/Appendix A links, no copying | §3, §1 |
| A5 clause 4 registration table maintained | §4 |
| A6 CI interop with §A.8 assertions | §5 |
| A7 attribution, package name, independence | §6, §1 |
| A8 breaking-change process in the release policy | §7 |

## 9. See also

* [VASM_SPEC.md](../../../VASM_SPEC.md) — internal implementation spec, including the bridge section.
* [VAS API reference](api.md) — `StepResult` and the stable `vas::` primitives.
* [Errors](errors.md) — `VASM2xx` codes and the alignment note.
* [VirtualASM index](index.md) — package overview and documentation map.
* [v0.2.5 release notes](../version/v0.2.5.md) — the snapshot that records this adaptation.
