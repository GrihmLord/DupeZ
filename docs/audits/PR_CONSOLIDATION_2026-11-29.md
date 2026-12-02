# PR consolidation — November 29, 2026

The repository landing page reads `main`. Pushing the development branch does not update that README. At this review, `main` remains at `77fb1d8` and the integration work is in [PR #84](https://github.com/GrihmLord/DupeZ/pull/84).

## Disposition of the ten open PRs

| PR | Reviewed outcome |
| --- | --- |
| [#71](https://github.com/GrihmLord/DupeZ/pull/71) | Incorporated checkout v7.0.1 into the unsigned-release workflow; the other workflows already use that pin. Consolidated into #84. |
| [#72](https://github.com/GrihmLord/DupeZ/pull/72) | Incorporated attest v4.2.2 into both release workflows. Consolidated into #84. |
| [#96](https://github.com/GrihmLord/DupeZ/pull/96) | urllib3 2.8.0 and its input constraint are already in #84. The bot's unrelated removal of the Windows pywin32 lock entry is rejected. |
| [#98](https://github.com/GrihmLord/DupeZ/pull/98), [#100](https://github.com/GrihmLord/DupeZ/pull/100) | Incorporated CodeQL analyze/init v4.38.3 together. Consolidated into #84. |
| [#99](https://github.com/GrihmLord/DupeZ/pull/99) | Incorporated upload-artifact v7.0.2 across all six call sites, including the newer hardware evidence and unsigned-release steps. Consolidated into #84. |
| [#102](https://github.com/GrihmLord/DupeZ/pull/102) | Pillow 13.0.0 and its constraint are already in #84. The bot's unrelated removal of pywin32 is rejected. |
| [#104](https://github.com/GrihmLord/DupeZ/pull/104) | Superseded by the reviewed certifi 2026.10.23 runtime lock in #84. Do not downgrade it to 2026.10.18 or remove pywin32. |
| [#105](https://github.com/GrihmLord/DupeZ/pull/105) | Rejected as a combined upgrade: it removes pywin32, updates PyQt without aligning the remaining WebEngine constraint, and would restore Scapy to a profile that deliberately removed it. Some upgrades are already incorporated; the others require the explicit follow-up below. Closing this proposal does not mean those upgrades or vulnerabilities are resolved. |
| [#84](https://github.com/GrihmLord/DupeZ/pull/84) | Integration PR containing the README, application fixes, evidence and consolidated workflow pins. Source integration is separate from public binary release approval. |

PR closures and merge results are recorded on GitHub; this table describes the reviewed dispositions, not a claim that `main` has advanced.

## Workflow validation

Thirteen action references were updated across six workflows, with two existing policy-test expectations updated to match. Each action commit was checked against its upstream tag: [checkout v7.0.1](https://github.com/actions/checkout/tree/v7.0.1), [attest v4.2.2](https://github.com/actions/attest/tree/v4.2.2), [upload-artifact v7.0.2](https://github.com/actions/upload-artifact/tree/v7.0.2) and [CodeQL v4.38.3](https://github.com/github/codeql-action/tree/v4.38.3). The annotated CodeQL tag was resolved to its commit.

Parsed workflow structure is identical after excluding action references: permissions, triggers, conditions, inputs, commands and release gates are unchanged. **156 existing CI policy, release policy, source-preflight and lock-verifier tests passed**, with zero failures, errors or skips. Ruff passed the changed Python test. Input fingerprints remained unchanged during validation.

These are local policy checks, not executions of the updated hosted actions. The earlier 4,425-pass source run and GPU/helper records remain bound to the application checkpoints in the [functionality audit](FUNCTIONALITY_VERIFICATION_2026-11-29.md). No application runtime, dependency lock or binary was changed by this consolidation. Compat testing remains pending.

## Work retained from the rejected grouped upgrade

| Proposed change | Current integration state / remaining work |
| --- | --- |
| cryptography 50.0.2, Pillow 13.0.0, urllib3 2.8.0 | Already retained in the canonical runtime lock. |
| PyQt/Qt 6.12.0 | Engineering Qt 6.12.1 evidence is separate from canonical source dependency adoption; migrate the complete compatible Qt profile, source mappings and acceptance evidence together. |
| pywin32 removal | Rejected. Preserve the Windows dependency and its hash-locked wheels. |
| Scapy 2.8.0 | Rejected for the selected distribution profile; Scapy was deliberately removed and native packet classification is used. |
| setuptools 84.2.1 | Retained build lock is 83.0.0. Its advisory remains a release blocker. Adopt and verify a patched build tool, regenerate the lock, rebuild and refresh source evidence. |
| PyInstaller 6.22.3, hooks 2026.9, build packaging 26.3 | Retained build lock remains 6.22.2 / 2026.6 / 26.2. Review as a coherent build-tool update, with fresh frozen builds and source records. |
| idna 3.20, zeroconf 0.151.5, sounddevice 0.5.6 | Not adopted by this consolidation. Review compatibility and regenerate/test the Windows lock without losing platform-specific dependencies. |

## Main-branch blocker

The active [main-release-integrity ruleset](https://github.com/GrihmLord/DupeZ/rules/21964214) requires a PR, resolved review threads and fourteen strict checks. There are no bypass actors. PR #84 has no submitted reviews or unresolved review threads at this review. Auto-merge is disabled in repository settings.

All fourteen checks at the preceding evidence head `2930da1` were stopped before starting by the GitHub account billing lock. Local test results cannot stand in for those required hosted check results. Billing must be restored, the current integration head must complete its checks, and the normal merge must succeed before the landing-page README changes.

No branch rules, default branch, billing setting, release tag or binary asset is changed by this work. Remaining public-release gates are documented in the [release runbook](../release-notes/BLOCKED_RELEASE_GATES_RUNBOOK_5.8.0.md).
