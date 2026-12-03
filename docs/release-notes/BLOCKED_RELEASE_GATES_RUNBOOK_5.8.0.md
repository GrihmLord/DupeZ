# Blocked Release Gates Runbook (v5.8.0)

This runbook completes the protected v5.8.0 artifact gates in strict order.
Source tests and a clean merge are prerequisites, not substitutes for testing
the exact frozen files that will be published.

## Current status — December 2

PR 84 and the refreshed README are on `main` at
`73530b85cf98f82ad92be1725a845c745ddc9d57`. Original protections were restored
after the expressly approved one-time exception; it provides no permission for
another bypass while billing is blocked.

The next candidate remains v5.8.0. An isolated CPython 3.14.10 / Qt 6.12.1
profile and setuptools 84.2.1 build lock are being validated. Keep its exact
target, wheel, native-source and artifact evidence separate from the historical
3.13 results below. Preparation alone does not clear canonical release gates.
Build and statically inspect both variants, run GPU safety checks, and leave
**Compat runtime testing pending**. The owner has deferred the remaining
licensing questions; keep those determinations unresolved while completing
technical source-delivery work.

## Historical status — November 29

GPL-3.0-only with corresponding source and the disclosed unsigned/manual-install
route remain selected. No new license-route or signing-route choice is needed.
All six evidence-backed distribution decisions remain unresolved.

The latest functionality checkpoint is `dd612b2c91725b49dc6bce005e3e1aec50494ce4`:
**4,425 source tests passed, 10 expected skips**, with Ruff/AST passing all
**504 Python files**. A normal UAC/helper startup and clean shutdown passed on
the earlier `8ed2782` GPU artifact. The subsequent map-status rebuild has its
own native, maintenance and safety-dry-run evidence. Compat remains pending.
The GitHub About text/topics are current; `main` still requires the 14 hosted
checks that billing prevents from starting. See the
[functionality review](../audits/FUNCTIONALITY_VERIFICATION_2026-11-29.md) and
[PR 84](https://github.com/GrihmLord/DupeZ/pull/84) for exact-artifact scope and
the latest pushed head.

## Earlier native checkpoint — November 29

Code checkpoint `ec83052e6f5610da5c0c6bfb06ce2aaf94741131` includes
asynchronous cancellable diagnostics, bounded IPv4/UDP/TCP classification,
WinDivert 2.2.2 input admission checks and new native mapping/build recipes.
Ruff and AST pass all **501 tracked Python files**.
Full source validation: **4,367 passed, 10 expected skips, zero failures/errors**.

| Current evidence | State and remaining boundary |
| --- | --- |
| Application rebuilds | Both fresh frozen builds pass exact-source/archive/native inspection with 114 native entries each and no System32 origins. |
| GPU runtime | GPU import/TLS maintenance, normal and forced-low-resource dashboard safety dry-runs, and the hash-bound Windows PowerShell 5.1 consumer pass; 34 fresh-profile UI tests also pass. |
| Compat runtime | Pending by owner instruction; no new UAC retry or Compat launch is part of this follow-up |
| QtCore compilation | Two fresh local QtCore-only builds produce identical DLL and import-library bytes; no QtCore runtime probe was run. Alternative-ABI Core-only work does not replace retained Qt/PyQt binaries |
| Source delivery | Two byte-identical source bundles retain 52 archives for 54 components. A fresh same-host recipient rebuilt IUP from delivered source and matched both prior alternative-toolchain artifacts; public access and complete corresponding-source obligations remain open. Complete public delivery and native replacement/relink obligations remain open |
| Package-index advisory review | 24 exact package responses contained no advisories on November 29; offline replay verifies the fresh build's identical dependency lock and all 24 captured responses (zero advisories) |
| Build-tool security | Setuptools 83.0.0 still matches GHSA-xmj3-9gf7-h52w; review/adopt a fixed build-tool version and refresh lock/build/source evidence. No waiver is recorded |
| Hosted checks | All 14 checks on pushed code head `ec83052e6f5610da5c0c6bfb06ce2aaf94741131` were blocked before execution by GitHub billing on November 29; see the [exact-head run](https://github.com/GrihmLord/DupeZ/actions/runs/46314417058) |
| Existing-release status update | Code checkpoint `ec83052` is pushed. Evidence/documentation updates and an existing v5.7.9 development-status note are prepared; the final PR/release-note update has not yet been observed. |

**CPython security adoption is a separate public-release blocker.** Retained
3.13.17 has not adopted the 3.13.18 security fixes; the read-only readiness and
distribution preflight now report that unresolved state. Select and verify an
appropriate patched Windows runtime/toolchain, update actual binaries and
source mappings together, rebuild both variants, and refresh the scoped tests
and delivery receipts. Do not clear this blocker by changing a label or
substituting a clean package-index scan.

The [Dependabot scope review](../audits/DEPENDABOT_SCOPE_2026-11-29.md) confirms the current 24-package runtime is outside the 47 main-runtime alert ranges, while the setuptools build-tool alert still applies. Runtime-only advisory results must not hide that separate remaining work. The [CPython 3.14.10 feasibility review](../audits/CPYTHON_MIGRATION_FEASIBILITY_2026-11-29.md) identifies an official binary route and available compatible runtime/test wheel metadata, without adopting or testing the new interpreter. Preserve the current checkpoint while planning that separate migration.

The refreshed NumPy/MSVC mapping leaves Microsoft source and redistribution
determinations unresolved. The retained WinDivert license record is preserved;
the current notice differs only by one removed extra terminal LF. Input and
notice equivalence do not establish licensing entitlement. The public Clumsy
review and mock tests do not close live packet, full feature/hotkey, or Laganator parity requirements.

See the [November 29 engineering follow-up](../audits/NATIVE_REBUILD_FOLLOWUP_2026-11-29.md),
[CPython security review](../audits/CPYTHON_SECURITY_REVIEW_2026-11-29.md),
and [PR 84](https://github.com/GrihmLord/DupeZ/pull/84). No billing/account change,
new release/tag, or complete source/license approval is inferred.

## Historical November 24 checkpoint

The following results belong to their stated older checkpoint. They are not
substitutes for November 29 results.

GPL-3.0-only with corresponding source and the disclosed unsigned/manual-install
route remain selected. No new license-route or signing-route choice is needed.

Clean checkpoint `1668606e2856296a757d2442d90fa226bdaae9eb` adds isolated
native compilation and source delivery to the Qt/PyQt 6.12.1, SIP 13.13.1
no-QtNetwork engineering profile. Both frozen builds pass source/archive/native
checks with 114 entries each and no System32 origins. The full suite records
**4,135 passed, 10 expected skips**; Ruff/AST pass all **486** tracked Python
files. GPU import/TLS maintenance, both dashboard safety dry-run profiles and
the hash-bound PowerShell 5.1 consumer pass. **Compat runtime remains pending
per owner instruction; no new UAC attempt or Compat launch occurred.**

Repeated compilation of IUP and upstream Clumsy with the private pinned
LLVM-MinGW toolchain produces identical bytes. IUP passes export comparison
and an inert control/image harness. Clumsy has data-only import/export checks;
it was not executed. Neither candidate replaces the managed runtime files.
The engineering source bundle covers 46 components and retains 45 archives;
complete native reconstruction, source/replacement mappings and public
source/relink delivery remain unfinished. No MSVC compiler was found in the
inspected PATH and Build Tools locations.
ImageFormats/Translations binary revision metadata and the tiny-WebP limitation
remain open. See the [native compilation and delivery audit](../audits/NATIVE_COMPILATION_SOURCE_DELIVERY_2026-11-24.md).

Before this checkpoint, all 14 hosted checks on pushed head
`03c867794045098f6a84599625a4d8072978da2d` were blocked before execution by
GitHub billing on November 24. Consult
[PR 84](https://github.com/GrihmLord/DupeZ/pull/84) for diagnostics on the newest push.
No account, payment or spending change is part of this work.

## Preconditions

- GitHub `main` requires a pull request, resolution of review conversations,
  and all 14 up-to-date exact-head checks; force push, deletion, direct update,
  and bypass are disabled.
- The `production-release` environment permits deployments only from `main`.
  DupeZ currently has one write-capable maintainer, so no independent-review
  claim is made; mandatory automated checks compensate until a second trusted
  maintainer can be required for review.
- After API-verifying those controls, repository variable
  `DUPEZ_RELEASE_GOVERNANCE_READY` has the exact value
  `protected-main-solo-maintainer-environment`; leave it unset while either
  control is absent.
- The 2026-09-04 read-only audit verified those settings and is preserved at
  `assessment/evidence/GITHUB_GOVERNANCE_AUDIT_2026-09-04.json`. Re-verify
  live settings before release because repository policy can change.
- Branch: `main` at the exact-head-validated v5.8.0 commit.
- Working tree: clean (`git status --porcelain` is empty).
- `packaging/license-policy.json` records owner evidence for every decision,
  and the root `LICENSE.txt` is compatible with the exact PyQt binding terms.
- Windows PowerShell 5.1 and Administrator access for protected phases.
- Inno Setup 6, current Microsoft Defender, and the expected build tools.
- Updater private key matching fingerprint `5555f0e8c31a40ed`.
- Authenticode inputs, unless the explicitly disclosed unsigned path is used.
- Passing GitHub Actions `Hardware Smoketest` evidence for this exact commit,
  exact canonical hardware suite, and measured post-cleanup process count, downloaded from
  the prepared private-target runner without target identifiers.
- GitHub authentication through `GITHUB_TOKEN` or `GH_TOKEN`.

<a id="owner-action-checklist"></a>

## Owner-action checklist (existing selections retained)

The owner has selected the explicitly disclosed unsigned/manual-install route
and approved GPL-3.0-only open-source distribution with corresponding source.
Those choices do not establish contribution rights, complete dependency-source
delivery, or passing release validation. The six licensing decisions remain
unresolved in `packaging/license-policy.json`; do not publish or mark them all
approved merely because `LICENSE.txt` now exists.

### Remaining owner inputs

1. Confirm the rights to distribute the original DupeZ contributions under the
   already-selected GPL-3.0-only route. Identify any employer, contractor,
   copied or outside contributions whose permission is not established. The
   release operator can then complete the dated project record and its hashes.
2. Identify the applicable Visual Studio edition/version and valid license
   basis held by the distributing person or organization, and retain the
   terms/evidence supporting distribution of the three unmodified MSVC runtime
   files. Microsoft makes redistribution conditional on that basis. Package
   signatures, an installed runtime, and the runtime's installation license
   are not proof of it. This does not establish that a purchase is necessary;
   the actual eligibility and terms must be reviewed. Keep private account or
   entitlement records private. See [Microsoft's redistribution terms](https://learn.microsoft.com/en-us/visualstudio/releases/2026/redistribution)
   and the [exact package review](../legal/MSVC_REDIST_PROVENANCE_REVIEW_2026-11-09.md).
3. State the actual Inno Setup use context and approve the applicable basis.
   The pinned 6.7.1 terms permit commercial use subject to their conditions;
   the vendor's purchase FAQ requests commercial support but does not make a
   purchase strictly mandatory. Do not infer noncommercial status from a free
   app or public repository. Record a purchased entitlement only if one is
   actually chosen. See the [pinned terms](https://github.com/jrsoftware/issrc/blob/is-6_7_1/license.txt)
   and [vendor FAQ](https://jrsoftware.org/isorder.php).
4. Review and approve the completed distribution determinations once the
   operator has demonstrated the exact notices, source/replacement route and
   public delivery. An owner answer cannot stand in for unfinished source
   mapping or delivery tests. No private keys or payment details belong in
   those records.

### 1. Resolve the GitHub Actions billing lock

The October 25 checks for prior pushed commit
`6fa81f48b1c96c949abe27b4822805914d128e78` all reported this annotation:

> The job was not started because your account is locked due to a billing issue.

All 14 checks were affected. The Python 3.12/3.13, Ruff, and AST-lint jobs had
no assigned runner and zero executed steps. See the
[affected Actions run](https://github.com/GrihmLord/DupeZ/actions/runs/40178258754).
This is an account-level start failure, not a failing test assertion. The owner
has not yet confirmed that the lock is resolved. Recheck the newest candidate
head after remediation; this dated observation is not a substitute for live
check results.

The November 1 local checkpoint `dbf4d62` passes both frozen archive/native
checks, GPU maintenance/manual-map lifecycle checks, and the full production
source suite (3,501 passed, ten expected skips). Following the earlier canceled
attempt, a newly owner-approved normal UAC retry passed Compat maintenance and
both normal/low-resource dashboard safety dry-run cycles. Its actual v4 report
passed the Windows PowerShell 5.1 consumer. These exact-build observations do
not establish packet effects, hardware/hotkey parity or protected-main release
validation; no further UAC retry is needed for these completed local checks.
See the [exact-build record](../audits/NATIVE_VALIDATION_2026-11-01.md).

The subsequent `008b1a0` checkpoint adds the frozen Qt graphics-environment
policy and passes 3,544 source tests with ten expected skips. Both rebuilt
variants pass archive/native checks, maintenance, normal/low-resource safety
dry-run lifecycles and the canonical evidence consumer. Compat used a fresh
normal UAC approval. See the [latest build and source-mapping record](../audits/QT_STARTUP_AND_ORIGINS_2026-11-01.md).

1. Sign into the GitHub account that owns `GrihmLord/DupeZ`. Open
   [Billing & licensing](https://github.com/settings/billing), then
   **Payment information**. For an organization-owned repository, use that
   organization's Settings > Billing & Licensing instead.
2. Review the actual account message and payment history. If an existing
   payment or authorization was declined, resolve it directly with GitHub or
   the payment provider. Updating payment information can trigger a charge for
   an existing paid product; review that commitment yourself. No payment,
   subscription, card update, or purchase is authorized by this runbook.
3. If there is no active subscription, balance, or payment issue to resolve,
   use [GitHub Support](https://support.github.com/contact) to request a billing
   lock review. A failed authorization hold can block Actions even on a Free
   account with no visible balance. Successful payment processing can take up
   to 24 hours. Follow
   [GitHub's account-unlock instructions](https://docs.github.com/en/billing/how-tos/troubleshooting/locked-account).
4. Check **Budgets and alerts** only if GitHub identifies an exhausted budget
   as a separate block. Do not assume this annotation means a budget must be
   increased, a paid plan purchased, or a spending cap disabled. Any applicable
   hard-stop budget can block usage; the owner must explicitly choose any
   spending change. See
   [GitHub's budget controls](https://docs.github.com/en/billing/how-tos/set-up-budgets).
5. Tell the release operator when GitHub confirms resolution. Rerun and obtain
   all required checks on the newest exact PR head. Preserve branch/environment
   protections; do not replace hosted evidence with local results or a bypass.

Do not paste payment details, invoices containing personal information, or
authentication secrets into the repository or this release record. No amount
due, required purchase, or free remediation outcome is assumed.

Suggested Support request (send privately, adding only the account information
GitHub requests):

> Please review the billing lock on the account owning GrihmLord/DupeZ. Actions
> checks on PR 84 fail before a runner or any steps start, with the annotation
> "The job was not started because your account is locked due to a billing issue."
> Example: https://github.com/GrihmLord/DupeZ/actions/runs/40072035110 . Please
> identify the payment/authorization issue or review and clear an incorrect lock,
> and tell me the available remediation. I have not changed spending limits to
> bypass it.

### 2. Confirm rights for the selected project license

`LICENSE.txt` contains the unchanged GNU GPLv3 text. The version-3-only choice
is recorded separately in
`packaging/license-evidence/project-distribution-terms-2026-10-24.txt`;
the sample "or any later version" notice in the GNU appendix does not change
that selection.

The remaining owner answer is whether the owner holds the original DupeZ
contribution rights or has permission to distribute those contributions under
GPL-3.0-only. Identify any outside, employer-owned, contractor-owned, copied,
or other third-party contributions whose permission is not already established.
Resolve exceptions before approving the project determination; do not invent
copyright ownership or erase existing notices. Third-party components keep
their own applicable terms.

After that answer, the release operator can record the actual confirmation and
date, hash the completed decision record and `LICENSE.txt`, and update only
the supported project decision. The current record deliberately does not
certify ownership or corresponding-source completion.

The pinned [PyQt6 6.11.0](https://pypi.org/project/PyQt6/6.11.0/) and
[PyQt6-WebEngine 6.11.0](https://pypi.org/project/PyQt6-WebEngine/6.11.0/)
PyPI packages identify GPL-3.0-only terms. A commercial PyQt purchase is not
required merely because software is sold when the applicable GPL obligations
are met. Do not silently substitute a proprietary distribution basis or assume
a commercial entitlement. See
[Riverbank's licensing FAQ](https://www.riverbankcomputing.com/commercial/license-faq).

### 3. State the Inno Setup usage context and decision

Record whether this use is commercial under the vendor's stated definition:
a for-profit organization, or an individual using Inno for for-profit work,
with annual revenue exceeding USD 5,000 or equivalent. Open-source/freeware
donations count toward that threshold. Do not infer the answer from the
repository being public or the application being free.

The [exact Inno Setup 6.7.1 license](https://github.com/jrsoftware/issrc/blob/is-6_7_1/license.txt)
permits commercial use subject to its notice and other conditions. The
[current purchase FAQ](https://jrsoftware.org/isorder.php) requests support
from commercial users but says purchase is not strictly required. The owner
may approve use under that existing permissive grant, or identify a separate
entitlement if they choose one. Do not claim an installed compiler proves a
purchased license, and do not require a purchase that the pinned terms do not
require. Record the owner's actual context and decision, not an invented
noncommercial classification.

### 4. Complete the six evidence-backed distribution decisions

The release operator can prepare the files, inventory, hashes, and validation;
the owner supplies the rights/usage answers and approves the actual
determinations. Approval must describe verified delivery, not promise that
unfinished engineering is already complete.

| Decision ID | Owner determination needed | Concrete evidence to prepare and verify |
| --- | --- | --- |
| `project-distribution-terms` | Already-selected GPL-3.0-only route plus confirmed contribution rights | `LICENSE.txt` and a completed dated project decision record |
| `pyqt-distribution-basis` | GPL-3.0-only basis for the actual derived PyQt6 distribution | Exact original/derived metadata, license texts, modifications and corresponding-source mapping. Assess PyQt6-WebEngine separately if its wheels are distributed in a source/development package |
| `qt-qtwebengine-distribution-basis` | Applicable terms for the exact retained Qt/native payload, including the Microsoft runtime redistribution basis | Exact component/license inventory and source/patch/build mapping; Microsoft package pins plus actual entitlement/terms evidence. Browser/QML and Qt Network are absent from the new frozen profile; assess separately distributed WebEngine/Chromium payloads on their own facts |
| `third-party-notices-delivery` | Approval of demonstrated notices for the selected release profile in every channel | Verified project/third-party notice payload and exact portable/installer payload hashes. Engineering notices and pinned license references do not alone prove public delivery |
| `source-and-relink-delivery` | Approval of a demonstrated source/replacement route with retained availability and applicable recipient rights | Exact-commit source, exact dependency sources/patches, usable rebuild/replacement and applicable installation instructions, independent recipient evidence and actual public-delivery record |
| `inno-setup-commercial-use-basis` | Actual usage context and selected permissive basis or separately evidenced entitlement | Pinned 6.7.1 terms, current vendor guidance and dated owner determination; no inferred purchase or noncommercial classification |

The policy schema is `dupez.license-policy.v1`. Each decision has only
`id`, `state`, `determination`, `evidence`, and `required_owner_action`.

- `unresolved` requires a null determination and an empty evidence list.
- `evidence-recorded` requires a nonempty owner determination and evidence.
- Each evidence object contains exactly `kind`, `reference`, and `sha256`.
  `sha256` is the lowercase 64-character SHA-256 of the referenced evidence.
- Prefer `kind: repository-file` with a safe repository-relative POSIX path
  such as `packaging/license-evidence/project-distribution-terms-2026-10-24.txt`.
  The preflight checks that the regular, non-reparse file exists and its hash
  matches. Rehash after any approved content change.
- `kind: external-record` is supported for records that should not be committed.
  Its reference and hash syntax are checked, but the preflight does not fetch
  or authenticate the external content. Independently review it; do not claim
  that schema validation establishes entitlement or legal compliance.
- Update `reviewed_on` to the actual review date in `YYYY-MM-DD` format.
  `release_state` stays `blocked` while any decision is unresolved; only when
  all six have evidence does it become `evidence-recorded`.

Set `DUPEZ_BOOTSTRAP_PYTHON` to the absolute path of the verified canonical
64-bit release interpreter, then validate completed records from the repository
root:

```powershell
& $env:DUPEZ_BOOTSTRAP_PYTHON -I scripts/release_preflight.py --license-distribution
```

An `evidence-recorded` state means a determination and pinned evidence exist;
it is not a legal opinion or permission to skip the remaining release gates.

### 5. Finish corresponding-source and recipient-rebuild engineering

The current `docs/legal/SOURCE_AND_RELINK_V5.8.0.md` and planned source ZIP
are a starting point, not proof of complete corresponding-source delivery.
The engineering work still must:

- Bind the application source, build scripts, dependency versions, exact
  dependency source archives, patches, and relevant build inputs to the
  shipped binaries. A generic upstream link or moving branch is not an exact
  source mapping. Verify and retain availability of the selected source route.
- Complete the applicable notices, source and replacement obligations for the
  actual retained Qt/native payload. The new frozen profile excludes browser,
  QML and Qt Network payloads. Assess WebEngine/Chromium separately if they are
  distributed through another source/development channel; absence from one
  executable is not evidence about another distributed package. Review
  [Qt's GPL/LGPL obligations](https://www.qt.io/development/open-source-lgpl-obligations)
  against the exact inventory and applicable terms.
- Document and test how a recipient changes the application or a covered
  library, rebuilds/replaces the frozen copy, and runs that modified copy.
  Temporary DLL extraction by a onefile executable is not, by itself, proof of
  a usable replacement/relink route. Preserve applicable reverse-engineering
  and installation rights; assess which installation-information duties apply.
- Validate the independent, keyless recipient recipe now documented in
  `docs/legal/SOURCE_AND_RELINK_V5.8.0.md`. It invokes the packaging specs in a
  separate clone rather than the protected finalizer, which requires the
  production Ed25519 updater key even for unsigned releases. Do not distribute
  that secret or weaken updater verification. The recorded October 24
  independent recipient tests establish their stated application/Python-library
  scope. New-profile wheel reconstruction and clean builds add engineering
  evidence, but do not establish retained native-library rebuild/replacement,
  complete corresponding-source mapping or public delivery. Preserve the exact
  checkpoint and scope of each test. A recipient rebuild is not an official
  update or release-approved artifact.
- Keep official DupeZ release publication on this runbook's protected finalizer
  and exact-byte validation sequence. Do not add a bypass flag to solve
  recipient rebuilding. This internal release process does not restrict
  downstream rights granted by the applicable licenses.

The independent recipient-build design requires review and verification before
the source/relink decision can claim completion. Owner approval of GPL source
publication does not turn this outstanding work into a completed deliverable.

## Canonical launcher

Start with the read-only status view:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/release.ps1 -Version 5.8.0
```

Progress is version-bound in `dist/blocked-release-gates-progress.json`. The
launcher also binds progress to the exact commit, release mode, and validation
policy. It ignores stale progress in read-only status, waits for protected
elevated phases, and refuses to perform GPU validation from an Administrator
shell. Use the explicit named phases below for the auditable release sequence.
`-Phase auto` may select the next non-publication phase, but it always stops
before publish; publication requires explicit `-Phase admin-stage-publish`.

Progress saves now flush a private sibling file before replacing the checkpoint.
An unsuccessful replacement leaves the previous checkpoint intact. Phase work
and reset take exclusive OS-handle ownership of
`dist/blocked-release-gates-progress.json.lock`; competing launchers fail without
starting a phase. The lock file stays on disk after normal completion: its
existence is not evidence that a release is still running. Do not delete it to
try to bypass a running launcher. Status remains read-only and unlocked.

If a launcher crashes after starting a phase, inspect its child processes and
external effects before retrying. Checkpoint persistence is not a transaction
covering builds, hardware tests, uploads, or publication. Automatic selection
is repeated after elevation, and selection is checked again under the lock.

Useful commands:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/release.ps1 -Phase status -Version 5.8.0
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/release.ps1 -Phase reset -Version 5.8.0
```

## Exact sequence

### A. Administrator: finalize exact artifacts

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/release.ps1 -Phase admin-finalize -Version 5.8.0
```

For the explicitly disclosed unsigned public route, append `-AllowUnsigned`.
The updater manifest still requires the protected Ed25519 key.
Keep that switch on every subsequent phase, including GPU validation,
Compat/manual, draft, and publish. Launcher progress is release-mode-bound, and
each phase fails closed if the switch is omitted.

### B. Standard desktop: GPU runtime validation

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/release.ps1 -Phase gpu-validate -Version 5.8.0
```

For the unsigned route, append `-AllowUnsigned` here and on every later phase.

### C. Administrator: Compat and manual validation

Before this phase, place the matching workflow artifact at
`dist/hardware-smoketest-evidence.json`. The recorder revalidates its commit,
passing/non-skipped test count, zero owned-process remainder, and every source
native size/SHA-256 against `packaging/binary-provenance.json`. Hardware runs
exercise source at the exact commit; frozen GPU/Compat hashes remain bound by
their separate runtime evidence. Draft staging then authenticates that local
copy against the successful exact-commit GitHub Actions run, exact artifact ID,
GitHub archive digest, and downloaded evidence bytes.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/release.ps1 -Phase admin-compat -Version 5.8.0 -Operator "YOUR_NAME"
```

For the explicitly disclosed unsigned public route, append `-AllowUnsigned`
so the manual evidence is bound to the attested unsigned distribution mode.

The manual recorder requires explicit observation of every listed behavior on
the exact GPU, Compat, and installer bytes. Do not record an unobserved pass.

### D. Administrator: create and verify the draft

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/release.ps1 -Phase admin-stage-draft -Version 5.8.0
```

Unsigned route:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/release.ps1 -Phase admin-stage-draft -Version 5.8.0 -AllowUnsigned
```

### E. Administrator: publish the verified draft

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/release.ps1 -Phase admin-stage-publish -Version 5.8.0
```

Unsigned route:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/release.ps1 -Phase admin-stage-publish -Version 5.8.0 -AllowUnsigned
```

## Required private evidence and public artifacts

- `dist/release-attestation.json`
- `dist/frozen-runtime-evidence-gpu.json`
- `dist/frozen-runtime-evidence-compat.json`
- `dist/hardware-smoketest-evidence.json` (private input; summarized in the
  public validation attestation)
- `dist/manual-release-validation.json`
- `dist/release-validation-attestation.json`
- GPU and Compat executables, versioned and stable installers
- updater manifest/signature, SHA-256 list, SBOM, lock-bound vulnerability
  review generated within the preceding 24 hours, provenance, and Defender
  report
- project `LICENSE.txt`, `SOURCE_AND_RELINK.txt`,
  `THIRD_PARTY_NOTICES.txt`, `license-payload.json`, and the exact-commit
  `DupeZ-v5.8.0-source.zip`

Frozen-runtime JSON is private, unsigned operator evidence with a 24-hour
freshness limit and per-invocation session binding. It is not cryptographic
provenance and must never be substituted for the signed release attestation.

Publication is permitted only after the draft is downloaded and every staged
asset hash matches the locally validated artifact.
