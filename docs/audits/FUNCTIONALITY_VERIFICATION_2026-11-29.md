# Functionality verification and GitHub alignment — November 29, 2026

This record separates source tests, frozen-artifact validation and live observations. It is not a claim that every feature works in every environment or that public release gates have passed.

## Completed checks

The full source suite at README checkpoint `8ec062f6ab3c70f21beed8b2385423790dcd7c9d` passed 4,413 tests with ten expected skips. During the live GPU check, the status bar incorrectly advertised GPU map rendering while the Map view correctly provided a manual URL. Code checkpoint `dd612b2c91725b49dc6bce005e3e1aec50494ce4` corrects that indicator: it follows actual readiness, loading/failure states and verified manual-URL availability. It updates on state signals, view switches and the existing status timer, without enabling embedded browsing or adding a timer.

At `dd612b2`, the full source suite passed **4,425 tests with ten expected skips** (six hardware opt-in cases and four Windows symlink-privilege cases), with zero failures/errors. Ruff/AST passed all **504 tracked Python files**. Sixty focused map/security/hotkey regressions passed. Source and tool fingerprints were unchanged through their recorded runs.

A fresh GPU-only build at that checkpoint passed exact-source archive and frozen-policy checks, all 114 native-entry origin/byte checks, import/TLS maintenance, normal and forced-low-resource dashboard safety-dry-run lifecycles, and the Windows PowerShell 5.1 evidence consumer. No Compat binary was built or run in this follow-up. The new GPU SHA-256 is `48a44745aefdebd6f29596630deab42ef8f844ca38485d4e2b0c627505ebe68b`.

See the [machine-readable verification record](FUNCTIONALITY_VERIFICATION_2026-11-29.json) and [GPU build evidence](../../packaging/license-evidence/functionality-gpu-build-2026-11-29.json).

## Successful live GPU session

After the user approved the normal Windows UAC prompt, the `8ed2782` GPU artifact authenticated its elevated helper, showed Engine Ready and zero disruptions, and applied the dark theme. Map manual-URL navigation, the fresh starter Account Tracker, Network Tools traffic monitoring and F1 shortcut status were inspected. Global disruption Start/Stop/Panic hooks were disabled in that fresh profile; the tray hook reported registered. This confirms those views opened, not that every action in them was exercised.

Normal Ctrl+Q shutdown returned launcher exit code 0; the helper observed its parent exit and shut down. Read-only process inspection found zero remaining GPU/Compat processes. The earlier incomplete authorization attempt remains preserved; it was not relabeled as a pass.

The existing user profile was not used because it contains an enabled overdue schedule. A fresh profile retained canonical helper authentication and logging paths. Default local discovery and background patch checking ran. No packet effects, Clumsy execution, capture, game interaction or live disruption hotkeys were activated. Installed executables and shortcuts were not replaced. See the [live session evidence](../../packaging/license-evidence/live-helper-startup-fixed-2026-11-29.json).

## What is still unverified

| Area | Remaining acceptance |
| --- | --- |
| Clumsy and native effects | Exact-artifact behavior on an explicitly configured owned lab target, including control state, bounded effects, stop deadlines and cleanup. |
| Disruption hotkeys | Background/tray/elevated-window key-release behavior and emergency-stop delivery during a controlled operation. F1 registration reporting alone is insufficient. |
| Account workflows and support exports | Existing source regression coverage passes; this live session did not perform CRUD, CSV/XLSX round-trips or support-bundle export. |
| Latest GPU artifact | Its source/build/maintenance/dry-run evidence is separate from the successful real-helper session on the earlier artifact. |
| Compat | Runtime testing remains pending by user instruction. |
| Installer and updater | Exact final installer fresh install, upgrade/uninstall and applicable signed metadata checks remain release work. |
| Dependencies and corresponding source | Retained CPython 3.13.17 and setuptools 83.0.0 findings, native reconstruction, actual public source delivery and six distribution determinations remain unresolved. |

## GitHub state

The audited default branch is `main` at `77fb1d8883c1942be163ff5f67c9794d38591d0f`. The latest development source and README are on the branch used by [PR #84](https://github.com/GrihmLord/DupeZ/pull/84); a push to that branch does not update the repository landing page's default-branch README.

The active `main-release-integrity` ruleset was read directly: pull requests, resolved review threads and 14 strict status checks are required, with no bypass actors. The ruleset prohibits deletion and non-fast-forward updates. At `8ec062f`, all 14 checks were individually confirmed to have been prevented from starting by account billing. Final-head status remains visible in the PR; no hosted pass is inferred from local tests.

Repository About text and seven topics were updated to match the project scope, then independently read back. Default branch, visibility and merge settings were preserved. The existing v5.7.9 release receives a development-note update only; its twelve assets and tag must remain identical. No new release, tag or installer is authorized by these observations.

The selected GPL-3.0-only/corresponding-source and disclosed unsigned/manual-install routes remain unchanged. See the [release runbook](../release-notes/BLOCKED_RELEASE_GATES_RUNBOOK_5.8.0.md) for owner actions and remaining gates.
