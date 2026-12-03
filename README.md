<div align="center">
  <img src="app/resources/dupez.png" alt="DupeZ logo" width="112" height="112">

# DupeZ v5.8.0

  <p><strong>Network testing, diagnostics, and connection analysis for Windows.</strong></p>
  <p>This checkout contains development source. The published release badge links to downloadable builds.</p>

  <p>
    <img src="https://img.shields.io/badge/platform-Windows_x64-0078D4?style=flat-square" alt="Platform: Windows x64">
    <img src="https://img.shields.io/badge/interface-PyQt6-41CD52?style=flat-square" alt="Interface: PyQt6">
    <img src="https://img.shields.io/badge/python-3.12%20%7C%203.13-green?style=flat-square" alt="Python: 3.12 or 3.13">
    <a href="LICENSE.txt"><img src="https://img.shields.io/badge/license-GPL--3.0--only-00B8D9?style=flat-square" alt="License: GPL-3.0-only"></a>
    <a href="https://github.com/GrihmLord/DupeZ/releases/latest"><img src="https://img.shields.io/github/v/release/GrihmLord/DupeZ?style=flat-square&amp;label=published%20release" alt="Latest published GitHub release"></a>
    <a href="#release-status"><img src="https://img.shields.io/badge/source_v5.8.0-in_preparation-D99A26?style=flat-square" alt="Development source v5.8.0: in preparation"></a>
  </p>

  <p>
    <a href="#getting-started">Getting started</a> ·
    <a href="#features">Features</a> ·
    <a href="docs/README.md">Documentation</a> ·
    <a href="CHANGELOG.md">Changelog</a> ·
    <a href="https://github.com/GrihmLord/DupeZ/releases">Releases</a>
  </p>
</div>

---

DupeZ brings packet-condition testing, live network diagnostics, and DayZ
connection tools into one desktop workspace. Reproduce latency, jitter, loss,
and temporary disconnects; inspect connection health; and export diagnostics
for troubleshooting.

It is designed for devices and networks you own or are explicitly authorized
to test, including private-server and local lab environments.

> [!NOTE]
> **This checkout contains v5.8.0 development source.**
> The [latest GitHub release](https://github.com/GrihmLord/DupeZ/releases/latest)
> has downloadable assets and version-specific notes. Local engineering builds
> and test records track progress toward public release.
> Public-release validation for this source remains incomplete.
> See [release status](#release-status).

## Features

| Workspace | What it provides |
| --- | --- |
| **Network-condition testing** | Scoped lag, loss, throttle, bandwidth limits, packet duplication, corruption, reordering, and temporary disconnect scenarios. |
| **Live diagnostics** | Traffic monitoring, latency views, connection mapping, device discovery, and adapter, firewall, driver, and server-health checks. |
| **DayZ connection tools** | Private-server reachability and A2S query checks, account tracking with CSV/XLSX import and export, and reviewed iZurvive map links. |
| **Repeatable workflows** | Presets, bounded sequences, schedules, dry-run previews, configurable hotkeys, and automatic stop deadlines. |
| **Desktop controls** | Collapsible and reorderable panels, themes, tray controls, a built-in guide, and a localhost OBS overlay. |
| **Support and privacy** | Redacted support bundles, local artifact inventories, retention previews, recovery checks, and operation reports. |
| **Automation and extensions** | A headless CLI with JSON output, an interactive shell, and signed bundles for trusted plugins. |

Standard packet effects use the bundled **Clumsy compatibility path**.
DupeZ verifies the requested controls and capture layer before accepting
startup. Explicitly namespaced native extensions use **WinDivert**; a failed
Clumsy launch does not silently switch engines.

Standalone Clumsy does not expose packet counters, so verified control state
does not establish that an effect reached its target. Live effect and hotkey
acceptance remain part of release validation.

## Release status

The **published release** badge links to downloadable GitHub release assets.
The **source version** in this README and [`app/__version__.py`](app/__version__.py)
identifies this checkout. Each published build is identified by its GitHub
release tag.

The refreshed application and README reached `main` through
[merged PR #84](https://github.com/GrihmLord/DupeZ/pull/84). Remaining release work
is tracked in the [v5.8.0 launch plan](docs/release-notes/LAUNCH_PLAN_5.8.0.md)
and [release runbook](docs/release-notes/BLOCKED_RELEASE_GATES_RUNBOOK_5.8.0.md).

| Area | Latest recorded state |
| --- | --- |
| **Source validation** | 4,425 tests passed with 10 expected skips at checkpoint `dd612b2`; lint and syntax checks passed across 504 Python files. |
| **GPU engineering build** | Native-file inspection, import/TLS checks, and normal and low-resource dashboard dry-runs passed for the rebuilt artifact. |
| **Live helper startup** | The `8ed2782` GPU artifact passed normal UAC authorization, authenticated helper startup, view navigation, and normal shutdown. The subsequent map-status rebuild has separate safety-dry-run validation. |
| **Compat runtime** | Runtime testing remains pending. |
| **Hosted CI** | The latest recorded checks were prevented from starting by GitHub billing. Local results do not replace hosted checks. |
| **Public distribution** | Dependency remediation, native reconstruction, source delivery, licensing determinations, and final release gates remain open. |

See the [functionality review](docs/audits/FUNCTIONALITY_VERIFICATION_2026-11-29.md)
and [startup audit](docs/audits/LIVE_HELPER_STARTUP_2026-11-29.md) for
artifact-specific results and the
[release runbook](docs/release-notes/BLOCKED_RELEASE_GATES_RUNBOOK_5.8.0.md)
for remaining actions.

The selected distribution route is **GPL-3.0-only with corresponding source**
and **disclosed unsigned/manual installation**. Unsigned releases are not
automatically executed by the updater.

## Getting started

### Requirements

- Windows x64. The target platform is Windows 11, with Windows 10 use limited
  to editions still receiving security updates.
- Python 3.12 or 3.13 for source use and development.
- Administrator approval for privileged packet operations. Read-only CLI
  maintenance commands can run from a normal terminal.

Native packet functionality also depends on the managed `WinDivert.dll`,
`WinDivert64.sys`, and `clumsy.exe` payloads under `app/firewall/`.

### Set up a source checkout

Open PowerShell and run:

```powershell
git clone https://github.com/GrihmLord/DupeZ.git
cd DupeZ

# Select the revision you intend to work on before installing its lock.
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-locked.txt
```

These commands use the repository's **canonical dependency lock**. The
restricted Qt 6.12.1 engineering profile has separate inputs and build evidence;
a standard source install does not reproduce that artifact. See the
[Qt adoption record](docs/audits/QT_6121_ADOPTION_2026-11-24.md).

Start the desktop application:

```powershell
.\.venv\Scripts\python.exe dupez.py
```

Windows may request UAC approval according to the runtime architecture.
Use **Tools → Diagnostics** to inspect startup readiness and **F1** to review
available shortcuts and actual global-hook registration.

### Run diagnostics from the terminal

These commands inspect local state without activating packet disruption:

```powershell
.\.venv\Scripts\python.exe -m app.cli diagnostics --json
.\.venv\Scripts\python.exe -m app.cli health --json
.\.venv\Scripts\python.exe -m app.cli storage status --json
.\.venv\Scripts\python.exe -m app.cli safety status --json
```

Create a redacted support bundle or explore the command interface:

```powershell
.\.venv\Scripts\python.exe -m app.cli support bundle
.\.venv\Scripts\python.exe -m app.cli --help
```

<details>
<summary><strong>More maintenance commands</strong></summary>

Run these from the same checkout and virtual environment:

| Command after `python.exe -m app.cli` | Purpose |
| --- | --- |
| `privacy scan --json` | Inventory local runtime artifacts. |
| `privacy retention --json` | Preview age-based retention decisions. |
| `recovery audit-status --json` | Check the local audit chain. |
| `recovery secret-store-status --json` | Inspect OS-backed secret-store health. |
| `pktmon plan --port 2302 --protocol udp --json` | Preview a filtered capture plan without starting a capture. |
| `performance smoke --json` | Run local benchmarks without the packet engine. |
| `report active --output-dir .\reports` | Write a scenario report with masked target information. |

</details>

## Desktop workflow

1. **Check readiness.** Review diagnostics, the selected target, and any saved
   schedules before starting a session.
2. **Preview the configuration.** Dry Run validates and audits the request
   without loading the packet engine.
3. **Run a bounded test.** Active operations require the authorized-use
   acknowledgement, an allowed target scope, and an automatic stop deadline.
4. **Review the result.** Inspect available health observations and operation
   reports, then export a support bundle if further diagnosis is needed.

### Keyboard shortcuts

| Shortcut | Window action |
| --- | --- |
| `Ctrl+S` | Scan the network |
| `Ctrl+D` | Stop all disruptions |
| `Ctrl+Alt+X` | Panic stop |
| `Ctrl+1` … `Ctrl+4` | Switch between Control, Map, Accounts, and Network Tools |
| `Ctrl+,` | Open settings |
| `F1` | Show shortcuts and global-hook status |
| `F2` | Open diagnostics |
| `Ctrl+Q` | Exit |

**Window shortcuts and global hotkeys are separate.** Settings → Hotkeys
provides opt-in global bindings: Start (`Ctrl+Alt+F8`), Stop All
(`Ctrl+Alt+F9`), and Panic Stop (`Ctrl+Alt+X`). Global actions fire on key
release. Start requires both emergency hooks; check F1 for registration
failures and the keys currently armed.

## Runtime architecture

| Variant | Process model | Current validation scope |
| --- | --- | --- |
| **GPU** | A normal-user GUI communicates with an authenticated elevated helper for privileged operations. | Live helper startup/shutdown passed on `8ed2782`; the later map-status rebuild has separate artifact and dashboard dry-run checks. |
| **Compat** | A single elevated process provides the legacy in-process architecture. | Runtime testing remains pending. |

The current frozen engineering profile uses Qt/PyQt 6.12.1 with **Qt Network
and embedded WebEngine excluded**. The Map view provides reviewed URLs to open
manually in a normal browser. The GPU filename does not imply that embedded
map rendering is currently available.

The GUI, core services, and elevated helper have separate package boundaries.
See the [architecture decisions](docs/adr/ADR-0002-key-architectural-decisions.md)
and [split-elevation design](docs/adr/ADR-0001-split-elevation-for-gpu-map.md).

## Data and privacy

Installed builds keep mutable data under `%LOCALAPPDATA%\DupeZ`, including
settings, histories, logs, reports, and crash dumps. Diagnostic logs are in
`%LOCALAPPDATA%\DupeZ\logs`.

Legacy-data migration copies recognized files, preserves existing destination
files, and reports conflicts. It does not automatically delete the original
files.

Support bundles contain redacted diagnostics and inventory metadata. Raw
captures, account exports, and historical archives may contain sensitive
information; review those separately before sharing. See the
[privacy guide](docs/user_guides/PRIVACY_FEATURES.md) and
[webhook credential-storage notes](docs/WEBHOOK_SECRET_STORAGE.md).

## Development

Install the pinned test tools into the source environment, then run the
non-hardware suite:

```powershell
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-test-locked.txt
.\.venv\Scripts\python.exe -m pytest tests/ -m "not hardware"
```

Hardware tests require a separately prepared Windows environment and explicit
local-target configuration. Unit tests and dry-runs do not establish live
packet behavior.

### Repository layout

```text
DupeZ/
├── dupez.py             # Desktop entry point
├── dupez_helper.py      # Elevated helper entry point
├── app/
│   ├── core/           # Orchestration, diagnostics, persistence, updates
│   ├── gui/            # Desktop views and controls
│   ├── firewall/       # Packet engines and managed native inputs
│   ├── firewall_helper/ # Authenticated helper boundary
│   ├── network/        # Discovery and connection analysis
│   └── themes/         # Application styles
├── tests/              # Unit, integration, and hardware-gated checks
├── packaging/          # Build specifications, policies, and source evidence
├── scripts/            # Build, validation, and support tooling
└── docs/               # Guides, architecture, audits, and release plans
```

### Builds and release preparation

Inspect release readiness without running application binaries:

```powershell
.\.venv\Scripts\python.exe scripts/release_readiness.py --version 5.8.0
```

| Entry point | Purpose |
| --- | --- |
| `packaging/build.bat` | Local legacy portable build; not a public-release entry point. |
| `packaging/build_variants.bat` | GPU/Compat packaging pipeline with distribution checks. |
| `scripts/release.ps1` | Protected release workflow; defaults to read-only status. |

Build output alone does not satisfy distribution policy. Follow the
[release runbook](docs/release-notes/BLOCKED_RELEASE_GATES_RUNBOOK_5.8.0.md),
[source/rebuild recipe](docs/legal/ENGINEERING_SOURCE_REBUILD_2026-11-24.md),
and [tooling guide](scripts/README.md) for the required inputs and evidence.

## Documentation and support

| Resource | Start here for |
| --- | --- |
| [Documentation index](docs/README.md) | Guides and supporting references |
| [Changelog](CHANGELOG.md) | Version history |
| [Roadmap](ROADMAP.md) | Planned work and acceptance criteria |
| [Launch plan](docs/release-notes/LAUNCH_PLAN_5.8.0.md) | Release progress and outstanding gates |
| [Source and relinking](docs/legal/SOURCE_AND_RELINK_V5.8.0.md) | Corresponding-source and rebuild obligations |
| [Security policy](SECURITY.md) | Private vulnerability reporting |

For bugs and feature requests, use
[GitHub Issues](https://github.com/GrihmLord/DupeZ/issues). Include the
application version, Windows version, reproduction steps, and a redacted
support bundle when relevant. Follow the security policy for sensitive reports.

## License and acknowledgments

Original DupeZ code is **GPL-3.0-only**. See [LICENSE.txt](LICENSE.txt) and the
[project license selection](packaging/license-evidence/project-distribution-terms-2026-10-24.txt).
Third-party components retain their own licenses. Outstanding distribution
determinations are tracked in
[the license policy](packaging/license-policy.json).

DupeZ builds on the work of:

- **[Clumsy](https://github.com/jagt/clumsy)** by
  [jagt / Chen Tao](https://github.com/jagt).
- **[Clumsy Keybind Edition](https://github.com/kalirenegade-dev/clumsy)**
  by [Kalirenegade](https://github.com/kalirenegade-dev).
- **[WinDivert](https://github.com/basil00/WinDivert)**, the Windows packet
  diversion library.

Maintained by **[GrihmLord](https://github.com/GrihmLord)**.
