"""Known unresolved interpreter review, separate from the PyPI advisory scan.

This records a retained target's disposition, not a general vulnerability scan
or permission to publish. A target change requires fresh binary/source evidence;
changing a version string cannot clear an unresolved native review.
"""
from __future__ import annotations

from scripts import verify_requirements_lock


REVIEWED_TARGET = "windows-cpython-3.13.17-x64"
REVIEW_DOCUMENT = "docs/audits/CPYTHON_SECURITY_REVIEW_2026-11-29.md"


def release_errors() -> list[str]:
    target = verify_requirements_lock.RELEASE_TARGET_ID
    if target != REVIEWED_TARGET:
        return [
            "Native interpreter security review is missing for the configured "
            "release target; verify replacement binaries and corresponding source."
        ]
    return [
        "Retained CPython 3.13.17 has unresolved security fixes in upstream "
        "3.13.18 (including CVE-2026-115557 and bundled Expat updates); "
        f"release blocked pending verified runtime adoption. See {REVIEW_DOCUMENT}."
    ]
