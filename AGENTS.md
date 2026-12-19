# Project overview

Saphir is a **sheep-dip**: a secure workstation that scans external media (USB disks) for malware before they enter the organization's network. It is built on **Safecor**, a multi-domain (multi-VM) operating system for security products, and runs on **Alpine Linux** (v3.20/3.21), distributed as a bootable ISO.

## Key functions

- Scan a whole USB disk, or a selected partition/files, via **multiple antivirus engines with a consensus verdict**: a file is infected if *any* engine flags it; clean only when all agree (`ANTIVIRUS_NEEDED = 2`).
- Copy only clean files to a second external disk.
- Generate a **PDF scan report** (Jinja2 + WeasyPrint) and copy it with the journal to the target disk.
- **Viewer**: a separate read-only file/preview browser (images, video, audio, Office, PDF) with Office→PDF conversion via LibreOffice; swappable with the main GUI on the same screen.
- Full system state machine: boot → analyze → copy → report → reset/shutdown, with an EMA-based remaining-time estimate.

## Tech stack

| Layer | Technologies |
|---|---|
| Language | Python 3.9+ (core); minimal C++ Qt (Viewer Qt Studio scaffold: `main.cpp` + QML) |
| GUI | PySide6 (Qt 6) + QML, Material Design, bilingual EN/FR, kiosk mode |
| Antivirus | ClamAV (`clamdscan`) + ESET Endpoint (in a trimmed LXC container) |
| Communication | MQTT via the Safecor API (`from safecor import Api, Topics`); custom protocol `saphir/analysis/{request,response,status,error,stop,resume,reset}` |
| Architecture | Multi-VM isolated domains (GUI, ClamAV, ESET); event-driven; MVVM (QObject signals ↔ QML); Template Method for AV controllers; bounded queue + worker pool |
| Packaging | Alpine `APKBUILD` packages (abuild), PyInstaller binaries, signed APK repo, bootable ISO (mkimg/apkovl) |
| CI/CD | GitHub Actions: change detection → `abuild` in an `alpine:3.24` container → rsync publish to the official repo |
| Dev | Local Docker (Alpine + APK repo), `DEVMODE` with mocks (no appliance needed), pytest, Doxygen |

## Repository structure

```
python/
├── gui/         # Main GUI app (entry: src/Saphir/main.py)
├── viewer/      # File viewer app (entry: src/viewer/main.py)
└── libsaphir/   # Shared library: AV controllers (Clam, ESET), enums, constants
setup/
├── packages/       # 8 APKBUILD packages (core, lib, gui, viewer, splash, av-clamav, av-eset, container-eset)
├── iso/            # Bootable ISO build (mkimg/apkovl)
├── infrastructure/ # Alpine/Safecor/Saphir repo sync scripts
└── docker/         # Local dev environment (Alpine + APK repo)
.github/         # CI/CD (build-all.yml)
docs/            # Technical documentation for AI coding agents (offline reference; see docs/Readme.md)
```

## Key code locations

- Main entry point: `python/gui/src/Saphir/main.py` → `ApplicationController.start()` (connects MQTT + Safecor API, loads `MainScreen.qml`).
- Central controller: `python/gui/src/Saphir/Saphir/application_controller.py` (mediator between the Safecor platform and the QML UI, owns the state machine).
- Analysis orchestration: `python/gui/src/Saphir/Saphir/analysis_controller.py`; consensus rule in `analysis_helper.py`.
- AV controllers: `python/libsaphir/src/libsaphir/` (`_abstract_antivirus_controller.py`, `_clam_antivirus_controller.py`, `_eea_antivirus_controller.py`).
- Multi-VM topology: `setup/packages/saphir/saphir/topology.json` (defines the three Safecor domains `saphir-gui`, `saphir-av-clamav`, `saphir-av-eset` + hardware profiles).
- PDF scan report: `python/gui/src/Saphir/Saphir/report_controller.py` (Jinja2 templates in `Saphir/templates/`, rendered with WeasyPrint).
- Remaining-time estimate: `python/gui/src/Saphir/Saphir/EMA_ETA_estimator.py` (exponential moving average).
- Viewer backend: `python/viewer/src/viewer/Viewer/application_controller.py`.

## Installation packages

- Saphir components are packaged into Alpine Linux packages (APK).
- The Alpine Linux packages definitions are in `setup/packages/saphir`.
  - `setup/packages/saphir/saphir` is the main package for the product and contains the `topology.json` file.
  - `setup/packages/saphir/saphir-av-clamav` is the package for the Domain `saphir-av-clamav` in which the ClamAV antivirus controller is deployed.
  - `setup/packages/saphir/saphir-av-eset` is the package for the Domain `saphir-av-eset` in which the ESET antivirus controller is deployed.
  - `setup/packages/saphir/saphir-gui` is the package for the Domain `saphir-gui` in which the main controller GUI is deployed. 
  - `setup/packages/saphir/saphir-lib` is a dependency package for other Saphir packages, it contains the python library `libsaphir`. 
  - `setup/packages/saphir/saphir-splash` is the package for the splash screen for Safecor boot process. 
  - `setup/packages/saphir/saphir-viewer` is the package for the Domain `saphir-viewer` in which the viewer GUI is deployed. 

# Project rules

## Build

- Versioning rule (scheme `MAJOR.MINOR.PATCH`, e.g. `2.2.0`):
  - A bug fix bumps the last digit (patch) only.
  - A new feature bumps the second digit (minor) and resets the last digit to 0.
  - The first digit (major) is bumped only by the product maintainer.
- **Timing rule**: Version bumps happen ONLY when cutting a new branch from `main`. Working within the same branch, or within a branch derived from another branch, does NOT trigger version bumps. The bump is a branch-start action, not a per-commit action.
- When the components versions are modified, the Alpine Linux packages (see the chapter `Installation packages`) must be updated to reflect the components versions. All the versions should be coherent.
- The python dependencies that are used only in development and tests must lie in the file requirements-dev.txt.
- The python dependencies that are used in production, in developpement and tests must lie in the file requirements.txt.
- The versions of the python package (pyproject.toml) and the version of the Alpine package (APKBUILD) must **always** match.

## Automation rules

- Never make a change on the GUI without confirmation.

## Coding standards

- Follow the existing naming conventions. The codebase is the reference; when in doubt, match the surrounding code.
- Use `ruff` format to format Python code consistently.
- Do not introduce unrelated formatting changes.

Naming conventions:

| Domain | Convention | Examples |
|---|---|---|
| Python — classes | `PascalCase` | `ApplicationController`, `EMAETAEstimator` |
| Python — methods / variables | `snake_case` | `start_transfer`, `remaining_time` |
| Python — private methods | double-underscore (name mangling) | `__set_system_state`, `__handle_disk_state` |
| Python — constants | `UPPER_SNAKE` | `ANTIVIRUS_NEEDED`, `TOPIC_ANALYSIS`, `DEVMODE` |
| Python — enums | `PascalCase` (no underscores) | `SystemAnalysisRunning`, `FileClean` |
| QML — components | `PascalCase` | `AnalysisPanel`, `FilesSelectionPanel` |
| QML — properties / bindings | `camelCase` | `systemState`, `queueSize`, `nbClean` |
| MQTT topics | `saphir/analysis/{request,response,status,error,stop,resume,reset}`; `system/...` | — |

- Comments, documentation and commits are in **English** (see *Documentation standards*).

## Linting and static analysis

- Use `ruff` check to detect linting issues, potential bugs, and violations of coding conventions.
- Run static analysis on all modified Python files, included newly added files.
- Do not suppress linting rules unless there is a clear justification.
- Use type checking and resolve any new type errors introduced by the changes.

## Issue tracking

- Every code commit must be linked to a GitHub issue. Search existing issues first; create a new one only if none fits.
- Ask the user for validation **before** creating an issue.
- One commit = one issue (atomic commits). A single issue may span multiple commits if they are tightly coupled, but the default is 1:1.
- All work that modifies existing code happens on a **dedicated branch** (never directly on `main`).
- Label every issue at creation time. Use component labels (e.g. `emulator`, `gui`, `libsaphir`) plus a type label (`bug`, `feature`, `technical-debt`, `testing`, etc.).
- Every issue must be added to the **"Saphir Kanban"** project.
- The issue's project status must reflect the actual state of the work:
  | Status | Meaning |
  |---|---|
  | **Backlog** | The issue is mentioned but needs refinement before it can be worked on. |
  | **Ready** | The issue is fully specified and ready to be worked on. |
  | **Not ready** | The issue has an unresolved dependency (another issue, external block). |
  | **In progress** | Work is actively being done on this issue. |
  | **In review** | Implementation and tests are complete; awaiting validation. |

## Quality gates
- **Never commit** before verifying the respect of the coding standards on the added code.
- Run formatting checks before committing changes.
- Resolve all linting errors before committing changes.
- **Never push** before running:
  1. The tests specific to the issue being worked on.
  2. The project's non-regression test suite (full `pytest` run).
     **Waived for documentation-only changes**: if every modified file is under
     `docs/`, `.opencode/`, or root-level documentation/ignore files
     (`README*`, `AGENTS.md`, `.gitignore`), item 2 does not apply.
     Item 1 still applies whenever the change adds or modifies testable code
     (e.g. `docs/certification/build/*.py` — run its own test suite).
- **Never push** without adding unit tests on the added code.
- **Never push** when the code coverage is under 85%.
- After push, the Github issue must be updated (task and status).
- **Never commit** before updating the documentation and the plans if needed.
- **Never push** before verifying that the components and packages versions are coherent and their versions have been increased if needed.

## Chat rules

- Respond in the same language as the prompt's
- Never commit or push unless explicitly asked to do so
- When the user asks an open question, don't start modifying the source code unless the discussion is finished and the user validates the changes to be done.

## Documentation standards

- Write documentation, comments and commits in english language even if the prompt is in another language.
- Markdown file names must be lowercase kebab-case (words separated by hyphens, e.g. `security-model.md`). Exceptions: `AGENTS.md` keeps its all-caps name; Readme files use the `Readme.md` convention (lowercase except the first letter, e.g. `Readme.md`, `Readme.fr.md`); skill files keep the `SKILL.md` name required by the OpenCode skill framework.
- Update the documentation in /docs and the Doxygen comments of the source code up to date when applying changes.
- Keep `Readme.md` / `Readme.fr.md` ("Current features") and the user manual (Saphir wiki, `User-manual.md`) in sync with user-visible changes.
- Keep `Readme.fr.md` (French language) and `Readme.md` (English language) in sync together.
- Use the documentation from **Safecor** to adapt the behaviour of Saphir.
- All the interactions of Saphir and Safecor must use Safecor's API.
- The integration layer between Saphir and the machine is Safecor **exclusively**.
