# PR reconciliation — December 2, 2026

This continues the [November 29 consolidation](PR_CONSOLIDATION_2026-11-29.md) after the interrupted cleanup. GitHub still serves the old README because protected `main` is at `77fb1d8`; the current source and README are in [PR #84](https://github.com/GrihmLord/DupeZ/pull/84).

## Reviewed dispositions

The initial December 2 inventory contained ten open PRs. #71 was already closed with its incorporation recorded. #98, #100 and #105 were also already closed without merging when rechecked; their replacements are reviewed below.

| PR | Disposition |
| --- | --- |
| [#72](https://github.com/GrihmLord/DupeZ/pull/72) | Closed as incorporated into #84: attest v4.2.2 in both release workflows. |
| [#96](https://github.com/GrihmLord/DupeZ/pull/96) | Covered by #84's urllib3 2.8.0 and constraint; reject the bot's unrelated removal of pywin32. |
| [#99](https://github.com/GrihmLord/DupeZ/pull/99) | Covered by #84's upload-artifact v7.0.2 across all six current call sites. |
| [#102](https://github.com/GrihmLord/DupeZ/pull/102) | Covered by #84's Pillow 13.0.0 and constraint; reject the unrelated removal of pywin32. |
| [#104](https://github.com/GrihmLord/DupeZ/pull/104) | Superseded by #84's reviewed certifi 2026.10.23 lock; do not downgrade to 2026.10.18 or remove pywin32. |
| [#107](https://github.com/GrihmLord/DupeZ/pull/107), [#108](https://github.com/GrihmLord/DupeZ/pull/108) | Consolidated CodeQL analyze/init v4.39.5 together in this change. |
| [#109](https://github.com/GrihmLord/DupeZ/pull/109) | Consolidated setup-python v7.1.0 across all thirteen current call sites, including exact-source preflight. |
| [#106](https://github.com/GrihmLord/DupeZ/pull/106) | Reject the mixed upgrade as proposed: it removes the Windows pywin32 lock entry and would restore Scapy to the current distribution profile. Preserve the remaining dependency work below rather than treating the closure as remediation. |
| [#84](https://github.com/GrihmLord/DupeZ/pull/84) | Integration change for application fixes, README, source/build evidence and workflow updates. It must satisfy the normal main-branch merge rules. |

GitHub is the authoritative record of closure/merge results. Consolidation into a PR does not mean the changes have reached `main`.

## Verification

The [setup-python v7.1.0 tag](https://github.com/actions/setup-python/tree/v7.1.0) was resolved to its upstream commit. The annotated [CodeQL v4.39.5 tag](https://github.com/github/codeql-action/tree/v4.39.5) was resolved to its commit. Their action manifests retain Node 24, and every input currently supplied by these workflows exists in the corresponding upstream manifest. No custom Python mirror or new credential input is configured.

Fifteen action references changed across nine workflow files; one existing policy assertion was updated to the new pin. Parsed workflow structure, excluding action references, is unchanged: permissions, triggers, conditions, Python version selections, commands and release gates are preserved.

**156 existing policy/preflight/lock-verifier tests passed**, with zero failures, errors or skips; Ruff passed the modified Python test. Input fingerprints remained unchanged through validation. These are local policy checks, not successful executions of hosted actions. The earlier full source and GPU/helper results remain bound to their recorded artifacts in the [functionality audit](FUNCTIONALITY_VERIFICATION_2026-11-29.md). This change does not rebuild binaries, activate packet effects or run Compat.

## Remaining work from #106

Closing an unsuitable combined update does not close its underlying security or maintenance work:

- The retained build lock still contains setuptools 83.0.0. Its security finding remains a release blocker; the proposed 84.2.1 must be reviewed, adopted and verified with fresh build/source evidence.
- Review the proposed build-tool combination of PyInstaller 6.22.3, hooks 2026.10 and packaging 26.4; the current lock remains 6.22.2 / 2026.6 / 26.2.
- Canonical Qt/PyQt adoption must remain distinct from the existing engineering Qt 6.12.1 build records. The proposed PyQt/WebEngine version lines, native source mapping and corresponding runtime acceptance require a coherent migration.
- idna 3.20, zeroconf 0.154.0, PyYAML 6.0.4 and sounddevice 0.5.6 are not adopted here; review compatibility and regenerate the Windows lock without losing platform-specific dependencies.
- cryptography 50.0.2, Pillow 13.0.0 and urllib3 2.8.0 are already retained in #84. Preserve pywin32 and the selected native packet-classification profile.

## Main and release status

The active [main-release-integrity ruleset](https://github.com/GrihmLord/DupeZ/rules/21964214) still requires fourteen strict checks and has no bypass actors. The preceding `6e1e92b` head has fourteen failed checks; its inspected annotation says the job could not start because of the account billing lock. Final-head checks and the normal merge result must be inspected on GitHub.

Moving #84 out of draft means the source integration is available for review/merge subject to those checks; it is not a binary release approval. CPython/security, source-delivery, distribution determinations and final runtime/installer acceptance remain in the [release runbook](../release-notes/BLOCKED_RELEASE_GATES_RUNBOOK_5.8.0.md). Compat runtime testing stays pending. No rules, default branch, billing setting, release tag, binary asset or Dependabot ignore rule is changed.
