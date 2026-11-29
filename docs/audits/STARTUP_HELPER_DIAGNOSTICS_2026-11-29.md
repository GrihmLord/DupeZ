# Startup helper diagnosis — November 29, 2026

The reported initialization dialog is consistent with the installed v5.7.9
GUI timing out before its elevated helper is ready. It does not establish
missing WinDivert files. Two observed log sequences show the helper finding
the managed files and becoming ready after the GUI has already reported
failure, by about 20 seconds and seven seconds respectively.

The Start menu shortcut points to the installed `DupeZ/dupez.exe`, whose PE
version is 5.7.9.0. The file is 252,184,361 bytes, SHA-256
`531d28a0542f6e9318edabe04d9538c01bb74e0341de59e63596255d37e67292`.
Data-only inspection of its Python 3.11 archive confirms a **15-second**
helper-readiness deadline. Source checkpoint `ec83052` already uses **90
seconds** after the elevation call returns. Updating repository files does not
replace that installed executable or its shortcut.

The [static review](../../packaging/license-evidence/installed-startup-deadline-2026-11-29.json)
retains the exact archive/module hashes and deadline instructions. No bundled
code was imported or executed, no code object was constructed, and no UAC,
helper, DLL, or packet operation was started during the inspection. PE version
metadata does not authenticate the installed source commit. These observations
support the timing diagnosis; they are not a live reproduction or a guarantee
that every startup failure has the same cause.

## Changes

The proxy preserves a safe, fixed initialization message while keeping its
boolean return contract. It distinguishes authorization refusal, launch
failure, early helper exit, readiness timeout, transport loss, and helper-side
initialization rejection. Arbitrary exception and protocol payloads are not
copied into these messages. A successful retry clears stale error details.

The controller carries this detail into the startup dialog instead of replacing
every split-helper failure with the administrator/WinDivert message. Managers
without a usable detail retain the existing fallback. Failed initialization
does not start dependent services. Authorization, privilege boundaries,
deadlines, native input checks and packet behavior are unchanged by this patch.

## Validation and limits

[147 targeted regressions pass](../../packaging/license-evidence/startup-helper-tests-2026-11-29.json)
under the ordinary Windows token, with zero failures, errors or skips. They cover
controller lifecycle, startup errors, helper transport/authentication, parent
binding, privilege gates, split-manager contracts, resource profiles, logging
and Qt startup. Ruff passes the four changed Python files.

A clock-controlled regression spends 120 simulated seconds in authorization,
then makes the helper ready 42 seconds after launch. Initialization succeeds
within the unchanged 90-second readiness window with one elevation attempt.
No real waiting, UAC or IPC connection is involved in that regression.

The earlier sandbox run retained seven private-ACL fixture failures and 140
passes. All seven were in auth-sentinel file-permission tests; the unchanged
tests passed outside the sandbox under the ordinary user token. No permission
check was weakened to obtain the passing result.

The installed program remains unchanged. A fresh local GPU engineering build
and its validation must be bound to their own checkpoint and artifact hashes;
the earlier native-build records do not attest new bytes. Compat runtime
testing stays pending. Live helper startup, hardware/global-hotkey behavior,
release approval, billing, and the previously documented Python/setuptools and
source/licensing blockers remain outside these regression results.

## Fresh local GPU build

The [new GPU build record](../../packaging/license-evidence/startup-gpu-build-2026-11-29.json)
binds the clean application checkpoint
`369c59d853c6a402b6fc13abe4d6b0ae346d2c10` to a 57,290,543-byte executable,
SHA-256 `1f2161613dcb15636d701b23eaf5c2f9d5b7bbabc3546a125b5e46c8fc6627fa`.
Its exact source archive is 25,804,397 bytes, SHA-256
`55abc05821809089543fec36ef338d3d9e90081594baace3f2a39bab4d0a4de3`.

Exact-source and frozen/native inspection pass with 114 native entries and no
System32 origins. GPU imports/TLS maintenance, normal and forced-low-resource
dashboard safety dry-runs, and the hash-bound Windows PowerShell 5.1 consumer
pass. All 1,186 tracked source files remain unchanged through the stages.
The initial harness rejected the system Git executable's legitimate hard links
before launching any child; its failed receipt is retained separately. The
corrected harness keeps the trusted Git resolver and pre/post byte checks,
while preserving the source and artifact locks.

The local executable is
`build/startup-diagnostics-20261129/runtime-checkout/build/runtime/DupeZ-GPU.exe`.
It is unsigned engineering output, not a new release asset or installation.
The real UAC and authenticated-helper startup path was not exercised; dashboard
safety tests skip that path. No Compat executable was built or launched for
this follow-up. Existing Python/setuptools, source/licensing and release-gate
limits remain explicit in the new record.
