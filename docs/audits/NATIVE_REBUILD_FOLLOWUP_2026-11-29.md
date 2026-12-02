# Native rebuild and security follow-up — November 29, 2026

**Engineering record. Source validation, both application builds, two QtCore
builds, two local source bundles and a fresh same-host IUP recipient rebuild are
verified. Public release remains blocked.** Results below retain their recorded
scope; local compilation and source access do not establish complete public
delivery, licensing determinations or release approval.

The retained engineering target is CPython 3.13.17, Qt/PyQt 6.12.1, and SIP
13.13.1 on Windows x64. Compat runtime testing remains pending by owner
instruction. No new Compat launch or UAC request is part of this follow-up.
The optional alternative-ABI QtCore probe remains unexecuted.

## Verified work available for the checkpoint

| Area | Recorded observation | Scope limit |
| --- | --- | --- |
| Full source validation | Checkpoint `ec83052e6f5610da5c0c6bfb06ce2aaf94741131` passes 4,367 tests with ten expected skips, zero failures/errors and unchanged tracked source. Ruff/AST pass all 501 tracked Python files. | Six opt-in hardware tests and four symlink-rights tests remain skipped; this is source validation, not complete release acceptance. |
| Diagnostics UI | Progress and cooperative cancellation run outside the Qt UI thread; managed resource checks distinguish file presence from packet operation. All 34 diagnostics/dashboard-hotkey tests pass in the fresh engineering Qt profile. | This extra offscreen profile run does not test global hotkeys against elevated windows, background/tray behavior or live packet effects. |
| Packet classification | Shared IPv4/UDP/TCP bounds checks reject incomplete transport interpretation, respect declared lengths, and exclude fragments from calibration. The focused parser/control/module run passed 322 tests. | Synthetic packets and mocked controls/transports; no live packet effect or game outcome is established. Counts are not the final full-suite result. |
| Public tool comparison | The public kalirenegade-dev Clumsy fork and pinned Duplicate, Disconnect, and pipeline contracts were reviewed. Existing duplicate-count translation and pipeline tests pass. | The user reports a direct conversation with Laganator's author and supplied no public reference. Its implementation and current-season equivalence remain unverified by this review. |
| Native loading boundary | WinDivert 2.2.2 managed-file pins, paired held-file verification, restricted dependency search, and post-open cleanup were reviewed. Independent mocked loader tests passed; inert-data mapping and rename attempts were blocked. | This verifies input admission behavior, not a live WinDivert driver session or an already-loaded driver's identity. Final native-guard test totals belong to the checkpoint record below. |
| NumPy runtime mapping | A November 29 collector rechecked the exact locked wheel, its RECORD entry, installed DLL bytes, AMD64 PE metadata, and Microsoft runtime version 14.40.33810.0. All eight recorded input pins matched. | Data inspection only. Microsoft source, redistribution basis, and any source-exclusion determination remain unresolved. |
| Package advisories | Official PyPI version-specific responses for 24 retained engineering packages listed no advisories during 2026-11-29 21:00:38Z–21:00:46Z. All captured responses replay identically against the verified identical fresh-build lock. | This is package-index coverage at the original scan time, not clearance of CPython or native libraries. The offline binding did not make new network requests. |
| Build-tool advisory scope | The current runtime is outside the affected ranges of 47 old-main runtime alerts. Setuptools 83.0.0 still matches the separate build-tool advisory GHSA-xmj3-9gf7-h52w. | The runtime-only scan does not cover that build dependency. Remediation remains open; no alert dismissal or waiver was made. |
| Qt build input controls | The expanded focused recipe suite passed 60 tests with no failures, errors, or skips. Two fresh guarded QtCore builds completed with identical DLL/import-library bytes; all 126 compact-record reference pins were independently rechecked. Failed-run recipe snapshots are retained. | Same-host alternative-toolchain Core-only compilation; no rebuilt DLL load, retained MSVC replacement or independent-machine reproducibility claim. |
| WinDivert license notice | The retained original matches the November 24 adoption record. A November 29 byte comparison proves the current notice removes exactly one extra terminal LF and preserves every other byte. | The historical record remains unchanged. This is notice normalization evidence, not a distribution determination. |

Detailed packet evidence is in the
[public parity review](PUBLIC_TOOL_PARITY_REVIEW_2026-11-29.md) and its
[test record](PUBLIC_TOOL_PARITY_TESTS_2026-11-29.json). The refreshed
[NumPy mapping](../../packaging/license-evidence/numpy-msvc-source-mapping-2026-11-29.json)
preserves the November 24 record and its exact older helper snapshot.

The package scan was run against lock SHA-256
`6418f8b9cc5691021a581ce6e7ce88f01d43dcab238e72d9b51e0a02384a48dc`.
Its local report is
`build/qt-native-followup-20261129/package-review/vulnerability-review.json`
(SHA-256 `314aae74e296c2792e9f0d089fe08c8df838fc31d11c16c8498890d21081f840`).
The request/response capture is `request-capture.json` in the same directory
(SHA-256 `c079062c9780c002c5e12b8344dd1a534feb41e2bce8df37fd0035ff68b98ffa`).
These ignored local files have not themselves been represented as public source
delivery. The offline verifier completed at 21:50:17Z, rechecked all 24 response
pins and five scanner inputs, and confirmed the fresh profile has this identical
lock and unchanged target metadata. Its public result is included in the
[application build record](../../packaging/license-evidence/qt-native-followup-builds-2026-11-29.json).

The license normalization receipt is
`build/qt-native-followup-20261129/windivert-license-normalization-2026-11-29.json`
(SHA-256 `ef49950eb540eed727e87dd01b0a708e4655c5f8ce969891fdb0feab377e3b58`).
The historical 61,349-byte notice has SHA-256
`14a0cb5214d536e4fdae6aa3f5696f981eeda106cd026e9794bba489ee79d628`;
the current 61,348-byte notice has SHA-256
`c00a04bf0dcca8f775da2825a52ab3bd8a5f815f8087078daebe0d751f542812`.
The helper verifies `original == current + b"\n"`, retains the original
`license_documents` reference, and does not rewrite the historical adoption
record. The application build record also includes this normalization proof;
the byte check does not attest which process performed normalization.

## Completed application builds and runtime checks

The 151,541-byte
[application build record](../../packaging/license-evidence/qt-native-followup-builds-2026-11-29.json)
has SHA-256 `f2bc4592761b9344f7a71f648ac41404892bf4456ed8a2abd744b6591e9e2f7e`.
It binds the source, both rebuilt artifacts and the validation receipts to
`ec83052e6f5610da5c0c6bfb06ce2aaf94741131`.

| Artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| Exact application source ZIP | 25,673,998 | `81363cba90fe5bb078a6a18c8019ced7d92ccda816308a503420cabe0efa5a63` |
| GPU executable | 57,287,945 | `bbe6b6086a26226e13b72f1b9a4ef7f4b2539279f3053893b6fdd96ff7c094c8` |
| Compat executable | 57,289,113 | `dc95e62191031cf917ce03000ed8570e0cd147846479f16130bc06a2551003ac` |

Both executables pass exact-source, archive and native-byte inspection with 114
native entries each: 83 from the locked build environment, 24 from verified
base Python, four managed inputs and three from the pinned private Microsoft
stage. Neither collects a System32-origin DLL. Qt Network remains excluded.
The generated notice payload contains 380 documents, including 307 Qt source
notices; notice count does not establish complete source or distribution rights.

The exact GPU artifact passes import/TLS maintenance and both normal and forced
low-resource dashboard lifecycles in production safety dry-run mode, with clean
exits and no crash files. The hash-bound Windows PowerShell 5.1 evidence consumer
passes using .NET hashing. The earlier consumer attempt's missing `Get-FileHash`
command is retained as a launcher failure after its contract check; it is not
silently converted into a successful invocation. Compat runtime is still pending,
with no fresh UAC attempt and no old runtime result reused for these bytes.

## QtCore failures and completed rebuilds

The local compilation campaign keeps failed attempts separate from completed
builds:

| Attempt | Observed failure | Disposition |
| --- | --- | --- |
| `core-a` | A project-type CMake probe omitted explicit shared-linker settings and selected an incompatible linker wrapper. | Failure receipt, log, and exact recipe snapshots retained. Explicit tool/link variables are forwarded to the probe. |
| `core-b` | CMake generation linked `windeployqt` against disabled Qt Network. | Failure receipt, log, and exact recipe snapshots retained. `FEATURE_windeployqt=OFF` retains Network exclusion. |
| `core-c` | With precompiled headers disabled, `qthread_win.cpp` uses `QSpan<const USHORT>` while only its forward declaration is visible; compilation failed at that type use. | Final receipt records configure exit 0, build exit 1, no guard error, unchanged source verification, and 41,291 held input files. Exact recipe snapshots are retained. This is a failed attempt, not a completed QtCore build. |

The pinned upstream source defaults `BUILD_WITH_PCH` to ON. QtCore's configured
precompiled header includes `qiodevice.h`, which includes `qspan.h`. Restoring
that upstream-default setting is the applied narrow configuration fix; it does
not require patching source or disabling the thread implementation. Compiler
workers are explicitly bounded to one or two, with two as the default. Both
fresh successful builds used one worker and retained thread support. This does not claim vendor support
for the alternative LLVM-MinGW toolchain or compatibility with the retained MSVC
Qt/PyQt ABI.

The final `core-c/receipt.json` under
`build/qt-native-compilation-20261124/` has SHA-256
`8fc5c3fb55a5cb25742151123efc848ae6891540a755d3171dd7abb3dff0c26f`.
The same directory's `qt-recipe-tests-final-20261129.xml` records the 60 passing
tests and has SHA-256
`aadeb1db8679f47dcd7c34510119a90d9e96a26525f2f0e99af847b82218f31e`.
The reviewed recipe has SHA-256
`fbaac22b95f9e4a5eb043611f9d503f987998241dd185dccf06e2ea52311bded`;
the reviewed guard helper has SHA-256
`22f4bf1ef04b6d89f2958650568e2fbc74ddbf1addea6804330ffb3926c037af`.
The guard change releases each validated path scratch buffer before yielding,
while preserving the file handle and before/after byte checks.

The completed [QtCore compilation record](../../packaging/license-evidence/qt-core-native-compilation-2026-11-24.json)
is 37,029 bytes, SHA-256
`325ec854058fbd2dc1b391f4932651a2035e9dd79efbd00d4c419eaffad8f2a9`.
Its November 24 filename identifies the campaign start; the final observation
is November 29 at 22:09:49Z. Individual attempt dates use retained receipt file
times with that local filesystem provenance explicitly recorded.

Both `core-d` and `core-e` finish configure and compilation with exit 0,
41,291 held inputs, unchanged source verification, no guard error and zero
owned child processes after cleanup. Source inputs and recipes match across
the two successful runs. Their CMake caches confirm PCH and threads ON, with
GUI, Network and `windeployqt` OFF. The compiler generated these equal outputs:

| Rebuilt artifact | Bytes in each run | SHA-256 in each run |
| --- | ---: | --- |
| `Qt6Core.dll` | 13,031,424 | `12df748c66f4647eca8b3f331faacbea445d1f5e61d2b7a765014b60869ca075` |
| `libQt6Core.a` | 2,396,722 | `30aad084e739acf6c1860e7f5fd311a5dc336522f3168b5ef089c79bc842d3aa` |

Data-only PE inspection records x64/PE32+, 7,358 exports and a zero image
timestamp. The proof covers QtCore and required upstream build tools, not
QtGui/Widgets/Network/PyQt compilation. No alternative QtCore runtime probe
was executed, no managed Qt/PyQt binary was replaced, and the result does not
reproduce historical MSVC binaries or establish a separate-machine rebuild.

The source archive literally records an `alpha1` prerelease segment. Preserve
that observation separately from the selected 6.12.1 source archive/version
and any future runtime observation. No native version was inferred by executing
the alternative QtCore candidate in this review.

## Source bundles and same-host recipient rebuild

The [source delivery record](../../packaging/license-evidence/qt-native-source-delivery-2026-11-29.json)
is 57,567 bytes, SHA-256
`25915e2fa59c3484e679819b938d94d14b437fc215e32c7e2b1bbe1935e16d9d`.
Two fresh bundles are byte-identical and each has a separate successful
verification process. All four create/verify processes exit 0 and their pinned
inputs remain unchanged. The collector rechecks 132 input fingerprints.

Each bundle contains 121 payload files plus its embedded receipt: 52 source
archives for 54 components, one exact application source ZIP, six context files,
16 evidence files, 38 recipes and four notice files. The 52 source archives total
292,219,039 bytes. The application and recipe checkpoint is
`ec83052e6f5610da5c0c6bfb06ce2aaf94741131`. The two uncollected source families
remain `runtime-msvc` and `runtime-msvc-numpy`.

| Repeated output | Bytes in each copy | SHA-256 in each copy |
| --- | ---: | --- |
| Engineering source bundle | 321,926,857 | `55af4a48cae4e6c4cac1ef2d54b0deb0a022e6e40e492320e36fb5ff4476e5a7` |
| External bundle receipt | 35,776 | `aa1aa2129cc7534db0a7ebd2910e91f660c67b8eb5dcf5e0967d680a502e111c` |

The initial source-bundle wrapper attempt failed before creating a bundle because
its isolated Windows profile lacked the LocalAppData known-folder directories.
Its exact wrapper, receipt and failure log remain retained. The corrected ignored
wrapper creates confined `AppData/Local/Temp` and `AppData/Roaming` directories
without loosening the frozen source validator or changing checkpoint recipes.

The [same-host recipient record](../../packaging/license-evidence/iup-recipient-rebuild-2026-11-29.json)
is 318,120 bytes, SHA-256
`dd3e21a5dd5d8910fc7618bdaaf3cbf246f1867bb1034b9c04072d50d8521d2b`.
Its collector completes with 204 directly checked input fingerprints plus the
revalidated delivered-source/object graph. It records a fresh directory populated from the delivered application ZIP, seven
recipe/patch entries and pinned IUP source. The recipient used no Git checkout
or original-checkout source fallback. Its separately pinned external compiler
and interpreter are existing same-host inputs; their complete sources and the
host Python/OS dependency closure are not newly delivered or attested.

The exact reviewed preparation plan is 9,713 bytes, SHA-256
`56b3610884ea26ac1dc6f1ed5955a5f8381d8f90fd6ec01518d4054d051937e4`.
The recipient compiles 161 C files from the 2,745-file patched source inventory.
All 164 commands succeed under owned-process cleanup. Its command arguments,
working directories, logs, compiled object hashes, tool/recipe pins and exact
DLL/import-library bytes are bound in the result. All 29 inert recipient-wrapper
tests pass, including seven focused outer-receipt controls.

| Recipient output | Bytes | SHA-256 |
| --- | ---: | --- |
| `iup.dll` | 1,244,160 | `6f883d57a8504981c78caf0136f1c5b9b6b0ba7860c6995a0303ddb2d5ea9b81` |
| `libiup.dll.a` | 151,134 | `1fc6e602e7f05339d5f5914ad65055606b1480a30dc1ea63d198a3b23aa9e511` |

These bytes match the earlier alternative LLVM-MinGW IUP builds. The rebuilt
DLL was not loaded, shipped binaries were not replaced, and the result does not
reproduce the original MSVC binary or establish a separate-machine rebuild.
Local bundles have not been published for public recipient access, and complete
native mapping, replacement/relink and distribution obligations remain open.

## Final evidence status

| Required record | Verified state and remaining boundary |
| --- | --- |
| Exact clean source checkpoint | Verified `ec83052e6f5610da5c0c6bfb06ce2aaf94741131` and the exact source ZIP above. |
| Full source validation | Verified 4,367 passed / ten expected skips / zero failures/errors; Ruff/AST pass 501 files. Full-suite and recipe/input hashes are bound in the application record. |
| QtCore repeated native builds | Verified fresh `core-d`/`core-e` receipts, preserved three failed attempts, actual cache settings, identical successful-run recipes, exact output pins and equal DLL/import-library bytes. Core-only scope and no runtime/replacement claim are retained. |
| GPU and Compat application rebuilds | Both executable pins, source/native/archive checks and effective inventory are verified above. Compat runtime remains pending. |
| GPU runtime checks | Exact-artifact import/TLS maintenance, normal and low-resource dashboard safety dry-runs, cleanup and the .NET-hashing PowerShell 5.1 evidence consumer pass. |
| Fresh-build package advisory binding | Verified identical lock, 24 captured responses, five scanner inputs and unchanged target metadata; no new network lookup or native/interpreter clearance. |
| Corresponding-source delivery | Two identical, separately verified local bundles retain 52 archives for 54 components. The fresh same-host IUP recipient rebuild passes from delivered source. Complete native mapping/relink and public recipient access remain open. |
| GitHub publication evidence | Code checkpoint pushed. All 14 checks on `ec83052` were blocked before execution by billing, observed November 29 at 21:52:14 UTC. Final evidence/docs push, PR update and existing-release note receipt remain pending. |

The exact-head hosted observation is retained at
`build/qt-native-followup-20261129/publication/checks-ec83052.json` and linked to
the [affected Actions run](https://github.com/GrihmLord/DupeZ/actions/runs/46314417058).
Every check reports the account billing lock, so these are jobs that did not
start, not failed local test assertions. The source preflight passes with six
unresolved policy warnings; the separate read-only readiness view also preserves
the six owner checks and explicit interpreter-security blocker.

## Blockers and retained limits

The [retained interpreter security review](CPYTHON_SECURITY_REVIEW_2026-11-29.md)
documents the CPython 3.13.18 adoption gap. A successful retained-input build or
a clean PyPI package result does not clear that blocker. The QtCore compilation
proof also does not rebuild or replace the retained QtGui, QtWidgets, QtNetwork,
PyQt bindings, or Microsoft runtime components.

The [CPython migration feasibility review](CPYTHON_MIGRATION_FEASIBILITY_2026-11-29.md)
identifies ordinary Windows x64 CPython 3.14.10 as an official binary route.
All eight version-specific runtime wheels have same-version CPython 3.14
artifacts, and the ten-distribution test lock has compatible wheel/dependency
metadata. This is read-only feasibility, not downloads, installation, adoption,
successful imports/tests or security clearance. The fixed 3.13 assumptions,
interpreter authentication, actual native versions, source mappings and complete
build/runtime checks still need a separately reviewed migration.

The [Dependabot scope review](DEPENDABOT_SCOPE_2026-11-29.md) and its
[public comparison record](../../packaging/license-evidence/dependabot-scope-2026-11-29.json)
retain all 48 open alerts observed against main: 47 runtime-package alerts and
one build-tool alert. Current runtime versions are outside those 47 ranges;
**setuptools 83.0.0 remains affected by GHSA-xmj3-9gf7-h52w** in the actual build
environment. Offline hash-required installs and the absence of the relevant
namespace metadata in 31 inspected wheels narrow the observed conditions but
do not patch the dependency or justify a waiver. The first fixed 84.1.0 candidate
was reviewed as metadata only. A selected fixed version, new lock/input pins,
build regressions and refreshed source/evidence are still required.

GPL-3.0-only with corresponding source and the disclosed unsigned/manual-install
route remain the owner's selected routes. Contribution rights, dependency
distribution determinations, complete source/relink delivery, and remaining
native mapping/reconstruction work must retain their actual unresolved state.
No payment, licensing entitlement, or release approval is inferred from these
technical results. GitHub billing remains a separate constraint, confirmed for
the pushed code checkpoint; any later evidence/documentation head requires fresh
exact-head diagnostics.

Any release-facing update in this batch is limited to the existing development
status note on v5.7.9. The current publication baseline has twelve assets and tag
commit `71c6b268049ede5f48fb378fed7dcc62b1c8e624`. A helper is prepared to preserve
the assets, tag, and text outside that note, but the final PR/release-note update
has not been observed yet. No new v5.8.0 release or tag is claimed as published
by this record.

## Related release and source records

The [launch plan](../release-notes/LAUNCH_PLAN_5.8.0.md),
[blocked-gates runbook](../release-notes/BLOCKED_RELEASE_GATES_RUNBOOK_5.8.0.md)
and [release validation runbook](../RELEASE_VALIDATION_V5.8.0.md) define the
remaining protected release process. This follow-up preserves the earlier
[November 24 compilation record](NATIVE_COMPILATION_SOURCE_DELIVERY_2026-11-24.md)
as historical evidence for its stated checkpoint.

The [engineering source/rebuild recipe](../legal/ENGINEERING_SOURCE_REBUILD_2026-11-24.md)
and source-bundle helper are deliberately frozen at the code checkpoint while
the current delivery evidence is collected. This documentation follow-up does
not rewrite those inputs or historical artifacts. The
[distribution basis](../legal/DISTRIBUTION_BASIS_V5.8.0.md),
[corresponding-source inputs](../legal/CORRESPONDING_SOURCE_INPUTS_V5.8.0.md)
and [source/relink obligations](../legal/SOURCE_AND_RELINK_V5.8.0.md) retain their
unresolved legal and recipient-delivery requirements.
