# Retained interpreter security review — 2026-11-29

The engineering profile still targets `windows-cpython-3.13.17-x64`. Its
source-mapping evidence describes those retained bytes; it does not establish
that all current interpreter vulnerabilities are fixed. The release distribution
gate and read-only readiness report now explicitly block this unresolved review.
Changing the target label alone does not clear it.

## Primary-source findings

[Python 3.13.18](https://www.python.org/downloads/release/python-31318/), released
October 25, 2026, is a security release with no Windows installers. Upstream lists
CVE-2026-115557 (compromised eMudhra intermediate keys), Expat 2.9.0 updates for
CVE-2026-77214 and CVE-2026-102633, CVE-2024-3220 (Windows mimetypes lookup), and
CVE-2026-114583 (tar extraction links), plus other standard-library fixes.

The [SSL issue](https://github.com/python/cpython/issues/160040) places the
certificate-chain mitigation in CPython's `_ssl` implementation. An OpenSSL
version check or the absence of Qt Network does not establish that this Python
mitigation is present. The [Expat issue](https://github.com/python/cpython/issues/158876)
identifies the bundled-library update. Our November 24 mapping still identifies
Expat 2.8.5 in CPython 3.13.17. These observations establish an adoption gap;
they do not prove an exploitable DupeZ input path for every listed advisory.

No 3.13.18 binary, source archive or patch has been adopted in this campaign.
The existing runtime and source pins remain truthful historical inputs. The
PyPI vulnerability scanner covers locked distributions, not CPython or all
libraries embedded in native binaries. Its clean result cannot clear this gap.

## Work needed to clear the blocker

1. Build a patched CPython 3.13 runtime using a verified, appropriately licensed
   Windows toolchain, or assess a supported upstream binary release and its wheel
   compatibility. A source-only tarball is not an installed runtime replacement.
2. Pin and inspect the actual interpreter, `_ssl`, `pyexpat` and their dependencies;
   update the fixed target metadata, source mappings and archive inventory together.
3. Rebuild both application variants, run interpreter-specific regression/import/TLS
   checks, and refresh source-delivery evidence. Compat execution remains pending
   under the owner's current instruction.
4. Replace this explicit unresolved disposition only after reviewing that evidence;
   retain all other security, source, licensing and publication gates.

Current clean builds are engineering validation of retained inputs, not security
clearance or a public release. The CPython target update remains separate from
the Qt Core alternative-toolchain compilation proof.
