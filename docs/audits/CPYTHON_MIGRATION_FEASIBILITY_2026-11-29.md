# CPython 3.14.10 migration feasibility — 2026-11-29

This is a read-only feasibility review, not interpreter adoption, runtime testing,
security clearance, or release approval. The verified engineering builds remain
on CPython 3.13.17; the interpreter release blocker remains open.

## Official Windows binary route

The recommended candidate for a separate build profile is ordinary, GIL-enabled
Windows x64 CPython **3.14.10**, using a version-pinned official NuGet package.
Python's documentation describes NuGet packages as suitable for isolated build/CI
environments and recommends installing versions side by side with explicit paths.
The [python 3.14.10 package](https://www.nuget.org/packages/python/3.14.10) is owned
by `CPython` and `steve.dower`, and was published October 26, 2026.
[Official NuGet guidance](https://docs.python.org/3.14/using/windows.html#the-nuget-org-packages).

The [3.14.10 release page](https://www.python.org/downloads/release/python-31410/)
also supplies Windows x64 installers, an install-manager manifest, checksums,
Sigstore verification material, and SBOM links. It dates the release October 25;
[PEP 745](https://peps.python.org/pep-0745/) records October 26. Preserve this date
distinction in acquisition evidence. The release includes the `ssl` eMudhra
distrust fix. PEP 745 currently schedules regular binary maintenance through
October 2027 and source-only security support through October 2030.

[CPython 3.13.18](https://www.python.org/downloads/release/python-31318/) was
released October 25, 2026, in source-only form. Python.org identifies 3.13.17 as
the final 3.13 release with binary installers. Remaining on the `cp313` ABI would
therefore require a separately reviewed source-build route; an official 3.13.18
Windows installer was not found.

## Wheel availability at current package versions

Each of the eight `cp313-cp313-win_amd64` runtime wheels in the current engineering
profile has a same-version `cp314-cp314-win_amd64` wheel published on PyPI:

| Package | Upload date of the CPython 3.14 Windows x64 wheel |
| --- | --- |
| [cffi 2.0.0](https://pypi.org/project/cffi/2.0.0/#files) | 2025-09-08 |
| [charset-normalizer 3.4.7](https://pypi.org/project/charset-normalizer/3.4.7/#files) | 2026-04-02 |
| [numpy 2.4.6](https://pypi.org/project/numpy/2.4.6/#files) | 2026-05-18 |
| [pillow 13.0.0](https://pypi.org/project/pillow/13.0.0/#files) | 2026-10-16 |
| [PyQt6-sip 13.13.1](https://pypi.org/project/PyQt6-sip/13.13.1/#files) | 2026-11-11 |
| [pywin32 312](https://pypi.org/project/pywin32/312/#files) | 2026-06-04 |
| [PyYAML 6.0.3](https://pypi.org/project/PyYAML/6.0.3/#files) | 2025-09-25 |
| [zeroconf 0.150.0](https://pypi.org/project/zeroconf/0.150.0/#files) | 2026-06-22 |

Seven corresponding PyPI wheel hashes already occur in `requirements-locked.txt`.
The engineering candidate's SIP 13.13.1 requires its own new reviewed artifact
pin: `pyqt6_sip-13.13.1-cp314-cp314-win_amd64.whl`, SHA-256
`f2f18b1410676b6a7651862ce99d17ba56b7c113fdbae2c231b395d69f0224d3`.
This is an availability observation; no wheel was acquired or installed.

The retained PyQt6, cryptography, and psutil wheels carry `abi3` tags. They are
eligible for ordinary CPython 3.14 under the
[stable ABI rules](https://docs.python.org/3.14/c-api/stable.html), subject to real
import and behavior testing. Do not substitute free-threaded `3.14t`: its native
extensions require a distinct ABI, and it does not support the limited/stable
ABI in this series.
[Free-threading extension guidance](https://docs.python.org/3.14/howto/free-threading-extensions.html#limited-c-api-and-stable-abi).

Pinned [PyInstaller 6.22.2](https://pypi.org/project/pyinstaller/6.22.2/) and
[pytest 9.0.3](https://pypi.org/project/pytest/9.0.3/) advertise Python 3.14 support.

The [official coverage 7.15.4 JSON metadata](https://pypi.org/pypi/coverage/7.15.4/json)
confirms the ordinary Windows x64 wheel
[`coverage-7.15.4-cp314-cp314-win_amd64.whl`](https://files.pythonhosted.org/packages/ee/90/219484e476d6e101ba0a444852579e05f5b75c37c611a42ed1190f73ef62/coverage-7.15.4-cp314-cp314-win_amd64.whl).
It is 225,259 bytes, was uploaded `2026-08-06T13:48:49.513627Z`, is not yanked,
and requires Python `>=3.10`. Its SHA-256 is
`f0204ed122758782970526057093f448051a39db9d810d4e344bb87a3546f425`;
that hash already occurs in the coverage entry of `requirements-test-locked.txt`.
The earlier project-page timeout was a retrieval limitation, not missing wheel
availability. Only JSON metadata was fetched; the linked wheel was not fetched.

The test lock contains ten distributions. Inspection of their installed wheel
metadata found coverage is the only package with a CPython-specific ABI tag.
Ruff 0.7.4 uses `py3-none-win_amd64`; the other eight use Python-independent ABI
tags supporting `py3-none-any`. All ten `Requires-Python` constraints admit 3.14.10, and
their active base dependency requirements match the pinned test versions when
evaluated for ordinary Windows CPython 3.14.10. The `coverage[toml]` extra's
conditional tomli dependency applies only through Python 3.11.0a6, so it does
not add a dependency for this target. This is metadata compatibility,
not an installation, resolver run, or successful Python 3.14 test result.
Keep test and build environments separate: the test lock pins packaging 26.3,
while the build lock pins 26.2. No lock was modified.

## Required migration evidence

Prepare a new isolated 3.14.10 profile with authenticated interpreter inputs and
the eight target-specific wheels. Validate interpreter, SSL/Expat/native versions,
dependency resolution, imports, source mappings, and actual behavior before
considering the interpreter blocker resolved. Rebuild both app variants and
repeat the source suite, archive checks, GPU maintenance/lifecycle checks and
Qt UI regressions. Compat runtime execution remains pending by owner instruction.

The existing implementation has explicit 3.13 assumptions in
`scripts/prepare_qt_adoption.py` (wheel tags), `scripts/prepare_qt_candidate.py`
(SIP filename), release-target validators, and the source-bundle helper's
`cp313` native filename mapping. Those require a separately reviewed migration;
changing only the version string does not establish security or compatibility.
The source helper frozen for the current evidence checkpoint must not be changed
as part of this documentation addition.

No downloads, installs, dependency-lock changes, source-helper changes, or
interpreter execution were performed for this review.
