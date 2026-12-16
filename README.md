# PCB Reverse Engineering Studio

**Free, open-source • Windows & Linux • Offline-first • Alpha v0.12.0 (not validated on real boards)**

A desktop workbench for reconstructing electrical connectivity from actual PCB photographs, component identification and technician-verified measurements. No paid AI API or website is required. Local AI is optional, and its findings remain hypotheses until independently verified.

## What works today

- Local projects with front/back PCB image import, smooth zoom/pan (only the visible region is rendered, so large photos stay responsive), per-side 90° rotation and mirror view, and two-photo stitching for boards larger than one shot (optional OpenCV; rejected automatically when the match is weak).
- Front/back registration from paired landmarks (similarity or affine, mirror detected automatically) with **quantified alignment error**: fit RMS, worst residual per landmark, and leave-one-out prediction error in pixels and millimetres. Parts on the other side are shown projected (dashed) to help locate pads and vias.
- Scale calibration from two points a known distance apart; the other side's scale is derived through the registration. Live cursor position in px and mm.
- Editable annotations (rename with automatic record updates, change type/marking/pins, move markers, locate pins) with undo/redo (Ctrl+Z / Ctrl+Y). Undo never erases the audit trail.
- **Local engineering knowledgebase** (offline SQLite): import cited knowledge packs and datasheet PDFs you are authorized to use, look up marking codes (with package/pin-count filtering and OCR-confusion variants), view cited pinouts with source conflicts flagged, full-text datasheet search. Lookups produce candidate identifications only; confirming needs written evidence. See [docs/KNOWLEDGEBASE.md](docs/KNOWLEDGEBASE.md).
- Marking OCR with Tesseract: several preprocessing variants and all four rotations, each reading with its confidence.
- Component detection proposals (classical computer-vision baseline, no trained weights) that you accept or ignore; precision/recall measured on held-out synthetic boards. OpenCV visual-line candidate preview.
- **Verification workflow** ([docs/VERIFICATION.md](docs/VERIFICATION.md)): a Verify queue with safe next checks; measurements with power state (resistance/continuity/diode refused on a powered board); instrument CSV import with technician-assigned endpoints; visible-copper pad-to-pad candidates; comparison of the verified graph with an independent KiCad netlist (precision, recall, false joins).
- Evidence-based connectivity with five separate classes: **verified (electrical)**, **visual candidate**, **inferred candidate**, **unknown / inconclusive** and **rejected**. Only verified records form nets; every other class stays separate in the data model, the UI and the exports (connectivity-report.json). Endpoints with no verified link are listed as unresolved.
- AI or imported proposals can never be created as verified. A person can reclassify a record only through an explicit dialog that requires written evidence; every change is kept in the record's history and the project audit trail.
- **Strict verification gate (v0.12):** a link becomes verified only with unpowered resistance/continuity readings between exactly its two pins (≤ 1 Ω, or up to 10 Ω / a bare tone with a written exception) or a precise reference to an authoritative document, plus a named reviewer and a confirmation that the copper path does not pass through a component. Diode, voltage, powered or ambiguous readings are refused. Each verified link stores a structured verification record that is re-checked on every load and save; links whose evidence no longer holds (and verified links from older projects) are **quarantined** for re-verification instead of being trusted. An open reading between two pins of one verified net is treated as a contradiction. Wrong readings can be retracted with a reason.
- **Safe concurrent editing:** the desktop app, the local web UI and scripts share an OS-level project lock; every save is compare-and-swap, so a change made elsewhere is never silently overwritten.
- Source photo SHA-256 hashes, append-only audit trail, schema migration (v1 projects open automatically), atomic saves and exports that refuse to overwrite without confirmation.
- **Native editable KiCad schematic** (`schematic.kicad_sch`, KiCad 7+): one generic symbol per component with its pins (pin names only where identified, `?` while the identity is a candidate), verified nets drawn as net labels, unresolved pins left unconnected (never marked "no connect"), and every unverified record listed in a note on the sheet. Nets → KiCad round-trip check re-reads the schematic with `kicad-cli` and confirms the nets equal the verified graph.
- **Engineering rule check (ERC)**: supply pins joined to ground pins, several pins of one part on one net, verified links supported only by a high-resistance reading, unresolved pins of confirmed parts, unconfirmed identities. Contradictions block the schematic and boardview exports.
- **Boardview** (`boardview.brd`, the text BRD format opened by OpenBoardView): parts and located pins on the front-photo frame (in mils when calibrated; back-side parts mapped through the registration), verified nets only; every pin without a verified net gets its own `UNRESOLVED_…` net. Pins without a recorded position are **left out, never guessed**, and listed in `boardview-manifest.json`, which also maps every BRD pin back to its original pin identifier (BRD itself has no pin numbers) and records the coordinate frame, calibration and registration error. Import a text BRD (with its manifest, to keep pin identifiers) to compare it with the verified graph. Selecting a connection highlights its whole verified net on the photo.
- **Audited export bundle:** every export includes `export-audit.json` (each file re-read and checked against the verified graph for false connections, split nets, missing components, renumbered pins and invented positions) and `export-manifest.json` (project revision, counts, audit outcome and SHA-256 of every file).
- Verified netlist JSON, generic net-labelled SVG, CSV tables, KiCad-style XML netlist exchange and project snapshot.
- **Circuit analysis** (Analysis tab) from verified links only: rails classified from pin names (candidate names flagged) with powered voltage readings taken against ground, power stages (converters with named input/output pins), and block hypotheses (decoupling, pull-up/down, resistive and feedback dividers) each listing its evidence, assumptions and the check that would confirm it. Coverage of pins on verified nets. A contradiction stops the analysis.
- **Diagnosis log**: symptom, linked readings, alternative causes and the next safe check kept apart; mains, high-voltage and battery-pack equipment require acknowledging qualified procedures; an entry is resolved only with a verified outcome. Studio gives no live-probing, injection or rework instructions.
- **Engineering report** (report.html, printable to PDF from any browser, or Markdown): photos with hashes, coverage, verified nets, rails, power stages, hypotheses, ERC, unverified records, measurements, diagnosis log, AI assistance summary, audit trail and an independent-review sign-off block.
- **Training studio** (Tools menu): build licensed datasets from reviewed projects (split by board family, every file hashed, private licences marked "do not publish", COCO export), tune the built-in detector on the train split and benchmark it on the held-out test split against the baseline, and keep versions in a local model registry with activation gates and rollback.
- **AI assistant with review queue**: local Ollama models (installed models listed, photo-capable ones flagged, model download through the local Ollama server), external-agent task export, and answers parsed into **proposals** (candidate connections, part identities, suggested checks) that you accept as unverified candidates or reject, each with a note. A model claiming "verified" is downgraded to inferred; endpoints that do not exist are dropped.
- **Optional cloud AI** (Anthropic Claude, OpenAI, Google Gemini), off by default: exact send preview and explicit consent for every request (any change after the preview, including to a photo's bytes, needs new consent), minimised project data (no name, notes, audit trail or file names), photos only when ticked, a monthly spending cap enforced on the worst-case cost (a local estimate reserved before each request under a file lock; also set a limit with the provider), and API keys kept in the OS credential store, an environment variable or the session only.
- Built-in Help → Setup & Downloads with installation instructions, model configuration, official links and installed-tool checks.

**Limitations:** Alpha software, not validated on any real board yet (see [docs/VALIDATION_PLAN.md](docs/VALIDATION_PLAN.md)). Projects saved by v0.11 or earlier open normally, but their verified links are quarantined until you re-verify them with a reading or a document reference. Registration accuracy has been measured only on the synthetic demo board so far, not on a real two-sided board. Component detection is a baseline measured only on synthetic boards (precision ≈0.79, recall ≈0.83 at IoU 0.5) and misses round parts. Copper candidates are surface-only. No multilayer reconstruction, real KiCad symbol/footprint library mapping, live cross-probing with KiCad or OpenBoardView, trained PCB-specific model or binary installer yet. The OpenAI and Gemini adapters have been tested only against mocked servers; the Claude adapter uses the official Anthropic SDK and was also tested against a mock. The generated KiCad schematic uses generic symbols and has been round-trip-checked only with KiCad 7.0.11 on synthetic boards. Hidden copper cannot be recovered reliably from exterior photos. Do not use output for manufacture or safety-critical decisions without independent verification.

## Download and install

### Installers (no Python needed)

No release has been published yet. Installers, a `SHA256SUMS` file and SBOMs are built by the "Build installers" workflow for every pull request (download them from the workflow run's artifacts). Tagged builds create a draft **pre-release** that the owner reviews before publishing; there is no stable release.
- **Windows 10/11 x64:** run `PCB-Studio-<version>-windows-x64-setup.exe`. It installs for your user only, without administrator rights, and adds a Start menu entry and an uninstaller. The installer is not code-signed yet, so SmartScreen may warn; check the checksum first.
- **Ubuntu 22.04+ / Debian 12+ x64:** `sudo apt install ./pcb-studio_<version>_amd64.deb`, then start "PCB Reverse Engineering Studio" from the applications menu or run `pcb-studio`.
- **Other x64 Linux:** unpack `pcb-studio-<version>-linux-x86_64.tar.gz` and run `pcb-studio-<version>/pcb-studio`.

Check an installation with `pcb-studio-cli --selftest`. Tesseract, KiCad and Ollama remain optional separate installs; see Help → Setup & Downloads. To build the installers yourself, see [docs/BUILDING.md](docs/BUILDING.md).

### From source

Download the [source ZIP](https://github.com/shubietah/PCB-Reverse-Engineering-Studio/archive/refs/heads/main.zip) or clone:

    git clone https://github.com/shubietah/PCB-Reverse-Engineering-Studio.git
    cd PCB-Reverse-Engineering-Studio

### Windows

Install 64-bit [Python 3.11 or 3.12](https://www.python.org/downloads/windows/) with Tcl/Tk and the Python launcher. Extract the source to a permanent directory. From PowerShell in the project root, review and run:

    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1

The process-only execution-policy flag applies to this invocation. The script creates a virtual environment, installs dependencies and starts Studio. No administrator rights are required for the application. Later double-click scripts\start-windows.bat.

### Linux (Debian/Ubuntu)

    sudo apt install python3 python3-venv python3-tk tesseract-ocr
    bash scripts/setup-linux.sh

Later run:

    bash scripts/start-linux.sh

Initial installation requires Internet access. OpenCV may need system libraries on some distributions. For core-only use, create a Python virtual environment and install requirements.txt instead of requirements-vision.txt, then execute run.py using that environment's Python.

## Local web UI

To open a project in your browser, use Tools → Open in browser (local web UI), or run `pcb-studio-cli --web <project or folder of projects>`. It serves the project from your own computer only, protected by a one-time link, and uploads nothing. You can review the board overlay, add and verify connections, record readings, accept or reject AI proposals, run the analysis and export, under the same evidence rules as the desktop. See [docs/WEB.md](docs/WEB.md).

## Offline AI and teaching the model

Install [Ollama](https://ollama.com/download) if desired. Open Help → Setup & Downloads for detailed steps, links and model checks. A candidate vision model is Qwen2.5-VL; use the exact tag listed by your Ollama installation. Example:

    ollama pull qwen2.5vl:7b
    ollama list
    ollama create pcb-engineer -f docs/Modelfile

Select the installed model name in the AI assistant. The 7B model requires several GB of storage and additional memory; smaller models may be appropriate for low-resource PCs. Model availability and licences vary. Download only models whose terms you accept.

The application sends the [engineering protocol](docs/AI_ENGINEERING_PROTOCOL.md) with each request. The custom Modelfile is prompt conditioning, **not fine-tuning**. The [training plan](docs/AI_TRAINING_PLAN.md) describes a local technical retrieval system, labelled board datasets, specialized vision models and optional fine-tuning. Neither trained PCB weights nor proprietary datasheets are included.

The app's AI HTTP request goes to 127.0.0.1:11434 only on explicit user action, without proxy or redirect. Ollama's own configuration determines whether its selected model runs locally; avoid cloud models for confidential projects. Photos are optional and resized for AI requests. External agent handover is manual: export, inspect the files, share only authorized material, then import findings as unverified notes. No automatic external uploads.

## First project

Open examples/demo_board with Open project. This is a synthetic two-sided training fixture (regenerate with `python scripts/make_demo_board.py`), not a real PCB or physical measurement. It shows every evidence class, five landmarks, a calibration and a registration; switch Side to back to see the front parts projected onto the mirrored back photo. Create a separate folder for each real project. Import both sides, add components and pins, record candidate connections and measurements, then verify direct electrical equivalence before marking links electrical. A continuity beep alone does not prove a direct copper connection. Green overlay lines represent recorded electrical links, not physical trace paths. Export to an empty separate folder. Unresolved links do not merge into verified nets; contradictory rejected links block verified export.

## Development and testing

    python -m unittest discover -s tests -v

On Linux without a desktop session, run the GUI smoke tests with `xvfb-run -a python -m unittest discover -s tests -v`. Set `PCB_STUDIO_REQUIRE_GUI=1` to make a missing display a failure instead of a skip (CI does this).

See [roadmap](docs/ROADMAP.md), [architecture](docs/ARCHITECTURE.md), [contributing](CONTRIBUTING.md), [security](SECURITY.md) and [changelog](CHANGELOG.md).

Current test evidence is recorded in [TEST_RESULTS.txt](TEST_RESULTS.txt) and [docs/PROGRESS.md](docs/PROGRESS.md); the v0.12 integrity work is traced finding by finding in [docs/INDEPENDENT_AUDIT.md](docs/INDEPENDENT_AUDIT.md) and reported in [docs/reports/v0.12-integrity-report.md](docs/reports/v0.12-integrity-report.md). GitHub Actions runs unit, integrity (including multi-process race tests), mocked-AI and GUI smoke tests on Windows and Linux with Python 3.11 and 3.12. All accuracy figures come from synthetic boards; real PCB accuracy, live Ollama inference and live cloud providers have not been validated.

## Privacy and licensing

Keep confidential images, measurements, projects and credentials outside this repository. Only use authorized boards and data. No third-party model weights are redistributed. Source code is MIT-licensed; dependencies, AI models and reference material retain their own terms. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). No warranty or guarantee of electrical accuracy.
