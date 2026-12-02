# Dependabot scope review — 2026-11-29

Read-only GitHub API observations found **48 open alerts**: 6 critical, 26 high,
15 medium (GitHub's moderate category), and 1 low. All are pip-package alerts:
47 reference `requirements-locked.txt`; one references
`packaging/requirements-build-locked.txt`. No alert was dismissed or changed, and
authentication was not broadened.

The observed default branch is `main`, at commit
`77fb1d8883c1942be163ff5f67c9794d38591d0f`. Both remote lockfile contents were fetched
at that immutable commit and verified against their Git blob identities.
[Default-branch runtime lock](https://github.com/GrihmLord/DupeZ/blob/77fb1d8883c1942be163ff5f67c9794d38591d0f/requirements-locked.txt),
[default-branch build lock](https://github.com/GrihmLord/DupeZ/blob/77fb1d8883c1942be163ff5f67c9794d38591d0f/packaging/requirements-build-locked.txt).

The comparison target is the verified engineering profile built from
`ec83052e6f5610da5c0c6bfb06ce2aaf94741131`, with 24 runtime distributions.

| Package | Open alerts | Default-branch pin | Current engineering pin | Result against these alert ranges |
| --- | ---: | --- | --- | --- |
| Pillow | 43 | 12.3.0 | 13.0.0 runtime | Main matches; current runtime does not |
| certifi | 1 | 2026.2.25 | 2026.10.23 runtime | Main matches; current runtime does not |
| urllib3 | 3 | 2.7.0 | 2.8.0 runtime | Main matches; current runtime does not |
| setuptools | 1 | 83.0.0 build | 83.0.0 build | Both match; remediation remains open |

All 48 alert ranges match the observed main pins. None matches the current
24-distribution runtime inventory. **The setuptools finding still matches the
current build environment** and must be tracked separately from the runtime-only
package scan. This comparison neither establishes complete runtime security nor
clears the interpreter, native-library, licensing, or release blockers.

## Current build-tool advisory

[GHSA-xmj3-9gf7-h52w](https://github.com/advisories/GHSA-xmj3-9gf7-h52w) is low
severity, affecting setuptools `>=38.2.2,<84.1.0`; the first patched release is
84.1.0. GitHub alert
[35](https://github.com/GrihmLord/DupeZ/security/dependabot/35) identifies the
build lock's 83.0.0 pin. The installed engineering environment's
`setuptools-83.0.0.dist-info/METADATA` independently confirms that version.

The advisory requires a crafted wheel's `namespace_packages.txt` to reach
setuptools' legacy `Wheel.install_as_egg()` path on Windows. It can create a
fixed-content `__init__.py` outside the requested directory with the installer's
permissions; the demonstrated destination parent already existed. The advisory
was published by the maintainer October 19 and reviewed/updated in GitHub's
database October 23, 2026.

The reviewed preparation commands use offline, hash-required pip wheel installs;
the two Qt preparers contain no direct `install_as_egg` call. A data-only ZIP
inventory of the 31 actual profile wheels found no
`.dist-info/namespace_packages.txt` members. These observations narrow the
conditions in this specific build, but do not establish an exhaustive call-path
proof, patch the installed package, or justify dismissal. No exploit was run.

## Candidate metadata only

[PyPI setuptools 84.1.0](https://pypi.org/project/setuptools/84.1.0/#files) provides
the following artifacts, uploaded October 19, 2026. Its metadata declares
Python `>=3.10` and MIT licensing. PyPI reports no Trusted Publishing/provenance
for these artifacts. A newer 84.2.1 release also exists; this note records the
advisory's first fixed candidate, not a final version-selection decision.

| Artifact | SHA-256 |
| --- | --- |
| `setuptools-84.1.0-py3-none-any.whl` | `5231689c6ac8156cd155cfb98c3fd6fb252c3e7e9bd3d78b64d3c55f132624c9` |
| `setuptools-84.1.0.tar.gz` | `23657205b63d4d31395ab917815247f694aafad28cd21316bf5fd45a51048ea0` |

No candidate artifact was downloaded, installed, or adopted. A future reviewed
build-tool update needs new lock/input identities, build and regression checks,
and refreshed source/evidence records. The current checkpoint's build and source
proof remains immutable.

## Reviewable scope record and local observations

The [published scope comparison](../../packaging/license-evidence/dependabot-scope-2026-11-29.json)
preserves every field of the reviewed local record. Its only byte change is CRLF
to LF normalization for repository policy; parsed JSON equality was verified.
The public file is 41,511 bytes, SHA-256
`ba05a5c678c7698eed5b8722ce5bd230fba090dde74a10ba42589b3e648ef6dc`.
All 42 referenced file fingerprints were verified against the retained local
inputs before publication. The record contains repository-relative paths and
public advisory/package URLs, with no private host paths or credentials found.

Ignored directory `build/dependabot-review-20261129/` contains the single-page
`alerts-open.json` response (requested maximum 100 alerts; observed 48), fetch
receipts, immutable main lockfile responses, the comparison recipe, and
`scope-comparison.json`. Requests used GET only with bounded process timeouts;
responses were size-checked before analysis. Every alert's exact affected range,
first patched version, manifest, main pin and engineering pin is preserved in
the scope record, together with input hashes and the 31-wheel metadata inventory.

The unchanged ignored original `scope-comparison.json` is 42,637 bytes, SHA-256
`c18b577db3d631dc9b2e0202df142ec06e5e20a0f62820b62f4d01c1b13ef4b1`.
These local observations are not a new comprehensive vulnerability scan or
release approval.
