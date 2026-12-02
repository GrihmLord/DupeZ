# Public tool parity and packet classification review

Review date: 2026-11-29. Scope: public upstream evidence, local source inspection,
synthetic packet classification, and mocked module/control tests. This review did
not load a WinDivert driver, start Clumsy, request UAC, disrupt live traffic, or
run the Compat runtime. It does not establish game outcomes or full runtime
parity.

## Public evidence

The user's Laganator reference comes from a direct conversation. Searches for
the supplied name and author did not establish an attributable public source
tree, release, or manual. That is an evidence limit, not proof that the tool is
private, absent, or ineffective. Its implementation and current-season behavior
remain unverified. No undocumented feature is attributed to it here.

The official [Steam stable notes](https://dayz.com/article/game-update/dayz-badlands-out-now/dayz-steam-patch-notes)
list 1.30.164289 for November 3 and also show 1.30.164393 dated November 30,
which is future-dated relative to this review. The latter includes logout-state
and server inventory-validation fixes; its publication is not proof that a
particular server already runs it. The [experimental notes](https://dayz.com/article/game-update/1-30-experimental-release/dayz-steam-patch-notes)
list 1.30.164423 dated November 25. Stable and experimental evidence must remain
separate. These documented changes are a reason to record exact platform,
client/server build and configuration in any later functional test. They do
not verify either tool's character-duplication behavior or a working timing preset.

The public [kalirenegade-dev Clumsy fork](https://github.com/kalirenegade-dev/clumsy)
documents custom hotkeys, presets, a bandwidth queue, hotspot support, and
disconnect. Its [v0.3.4 release](https://github.com/kalirenegade-dev/clumsy/releases/tag/0.3.4)
identifies timer and disconnect additions. These pages were checked on the
review date; the release page's short date alone is not used as evidence of
recent development or current-season compatibility.

Pinned source at `bc87e73066168520d76122c9165e99ea703b166c` establishes these
specific contracts:

| Contract | Primary source | DupeZ evidence |
| --- | --- | --- |
| Duplicate count includes the original packet; added copies are count minus one. | [duplicate.c](https://github.com/kalirenegade-dev/clumsy/blob/bc87e73066168520d76122c9165e99ea703b166c/src/duplicate.c), file metadata last changed 2024-08-20 | Existing tests verify DupeZ's additional-copy count is translated to Clumsy's total count in both controls and presets. Packet duplication does not establish application-state duplication. |
| Disconnect removes packets selected by its direction controls. | [disconnect.c](https://github.com/kalirenegade-dev/clumsy/blob/bc87e73066168520d76122c9165e99ea703b166c/src/disconnect.c), file metadata last changed 2024-08-24 | Existing tests verify representable parameters and reject native-only disconnect behavior when selecting the Clumsy path. |
| Module order is lag, drop, disconnect, bandwidth, throttle, duplicate, out-of-order, tamper, reset. | [main.c](https://github.com/kalirenegade-dev/clumsy/blob/bc87e73066168520d76122c9165e99ea703b166c/src/main.c), file metadata last changed 2024-08-24 | Native pipeline tests verify ordering and delayed continuation through downstream duplicate/drop modules. |

The [WinDivert 2.2 manual](https://reqrypt.org/windivert-doc.html#filter_language)
lists `inbound` and `outbound` filter fields for NETWORK, not FORWARD. FORWARD
traffic passes through the host. DupeZ's existing native IPv4 path derives
device-relative direction from source/destination addresses; this review did
not replace that logic. The manual also limits the injection use of the
address's Outbound field to NETWORK and notes checksum-offload exceptions, so
classification validation does not reject packets solely for unchecked
checksums. These are layer and parsing rules, not evidence of observed live
packet effects.

[WinDivert issue 391](https://github.com/basil00/WinDivert/issues/391), opened by
kalirenegade-dev on 2025-06-10, reports the FORWARD direction symptom. A community
reply on 2025-09-25 recommends endpoint comparison. The report is useful context;
the manual is the authoritative contract. The existing `test_forward_hotpath.py`
checks helpers and mirrors of endpoint decisions, not a live forwarding capture.

## Reproduced and fixed

All three heuristic classifiers used insufficient datagram bounds. Invalid IHL,
fragments, truncated transport data, and trailing buffer bytes could be assigned
transport categories. The flow classifier could then learn false ports/sizes
from incomplete traffic. The first regression run reproduced **37 failures and
15 passes** across 52 cases before the fix.

The shared `app/firewall/packet_headers.py` now checks IPv4 header and total
length against captured bytes and returns no transport bounds for both initial
and subsequent fragments. UDP classification uses its declared datagram length;
TCP classification checks its header offset. Invalid or incomplete data yields
UNKNOWN/OTHER and does not train flow calibration. Valid options, DF-only
packets, and extra bytes beyond UDP/IP declared lengths are covered. Category
documentation now states that size buckets do not prove application semantics.

The length/fragment rules follow [RFC 791, section 3.1](https://www.rfc-editor.org/rfc/rfc791),
UDP length follows [RFC 768](https://www.rfc-editor.org/rfc/rfc768), and TCP header
offset follows [RFC 9293, section 3.1](https://www.rfc-editor.org/rfc/rfc9293.html#section-3.1).
This changes classification only. No packet mutation, forwarding, drop,
reinjection, driver, or backend-selection implementation was changed. Existing
callers retain their policy for UNKNOWN/OTHER traffic. The extension test
fixtures were corrected to declare their real IP/UDP lengths; assertions were
not weakened.

## Verification and remaining coverage

Python 3.13.17 / pytest 9.0.3, existing pinned test environment. TEMP/TMP were
inside the workspace, and Qt controls ran with `QT_QPA_PLATFORM=offscreen`.

| Area | Result and limit |
| --- | --- |
| Bounds regression suite | 52 passed after the fix; malformed/fragmented headers, UDP/TCP bounds, valid options, padding, and calibration isolation. |
| Classifiers, extension, direction helpers | 82 passed including the new regressions. |
| Expanded controls and module suite | 322 passed in 18.92 seconds across 15 test files; includes the 82 above, so counts are not additive. |
| Static checks | Ruff passed on all six changed/new Python files; tracked diff whitespace check passed. |
| Actual installed Clumsy control readback | Not exercised here; GUI automation mocks establish contracts only. |
| Packet timing, throughput, bidirectional delivery, emergency stop, and recovery | Still require an approved isolated network test with measured observations and cleanup verification. Mock send success is not observed wire delivery. |
| IPv6 classification and fragment reassembly | Unsupported by these classifiers; remain neutral/unknown. No new support is claimed. |
| Compat runtime | Left pending as requested. |
| Laganator and current-season game behavior | Unverified; no claim of equivalence or effectiveness. |

The exact command, selected files, and artifact hashes are recorded in
`PUBLIC_TOOL_PARITY_TESTS_2026-11-29.json`. The local XML result is
`build/public-parity-temp/classifier-parity-results.xml`; it is an ignored local
artifact, not a publicly delivered binary or release artifact.

Release evidence should retain these scope limits. A release description must
not convert mock coverage into a claim that every feature works on a particular
server, game season, driver installation, or runtime.
