# Changelog
## 0.11.0 Alpha — M9 local-only web UI
- web.py serves a browser UI and a versioned JSON API (v1) over the same core. Only these actions are exposed: add/reclassify/delete connection, add measurement, decide AI proposal, add/move part, notes. It also provides analysis, report and export. Every evidence rule applies unchanged.
- Local only:
  - loopback bind enforced in code;
  - a per-launch 256-bit token, passed in the URL fragment;
  - Host and Origin checks;
  - strict CSP with no external resources;
  - JSON bodies limited to 1 MiB;
  - no request log.
- Revision checks stop the browser and the desktop from silently overwriting each other. The desktop app now asks before saving over a project.json changed by another program.
- Tools → Open in browser (local web UI) runs the server in a separate process. `pcb-studio-cli --web FOLDER [--port N] [--no-browser]` also starts it. The self-test exercises it and the installers bundle it.
- docs/WEB.md: usage, security model and API reference.
## 0.10.0 Alpha — M8 installers and packages
- Self-contained builds made with PyInstaller (packaging/pcb-studio.spec, packaging/build.py). They include Python, Tk, Pillow, headless OpenCV, NumPy, pypdf, keyring and the Anthropic SDK, and never include model weights or credentials.
- Windows: per-user Inno Setup installer (no admin rights, Start menu entry, uninstaller). Linux: .deb (/opt/pcb-studio, desktop entry, declared X11/font dependencies) and a portable tar.gz. SHA256SUMS for every build.
- New command line: `pcb-studio-cli --version`, `--selftest` (headless end-to-end check of the core and all exports) and `--gui-smoke SECONDS`; `python -m pcb_studio` also works. The build stops if the frozen self-test fails.
- Reproducible Linux packages: SOURCE_DATE_EPOCH for archive and zip timestamps, sorted entries. Two builds of one commit are byte-identical.
- CI (build.yml): builds on Ubuntu 22.04 and Windows; installs on clean Ubuntu 22.04/24.04, Debian 12 and Windows, runs the self-test and GUI smoke, then uninstalls and checks removal. Tags create a draft release.
- Bundled docs are found inside installed builds (resources.py). Setup & Downloads shows the installation type and links to the releases page. The vision extra now uses opencv-python-headless, which cuts the build from 481 MB to 284 MB.
## 0.9.0 Alpha — M7 training studio
- training.py: datasets from reviewed projects with mandatory licence, source and board family; family-level train/val/test split with leakage check; labels only from reviewed data (outlines, confirmed identities, pin anchors, verified nets, rejected pairs); SHA-256 manifest; COCO export; synthetic CC0 dataset generator.
- Detector tuning (grid search on train, val/test reported, baseline compared on the same held-out split) and a per-user model registry: versions with dataset hash, metrics and licence; activation requires held-out metrics; lower-scoring versions need a written override; rollback; weight files hash-verified.
- Detect uses the active registered detector version and records it on each proposal. Tools → Training studio in the GUI.
## 0.8.0 Alpha — M6 analysis and reports
- analysis.py: rails, power stages and block hypotheses (decoupling, pull-up/down, divider, feedback divider with marking ratio) from verified nets, pin names and identities only; every hypothesis carries evidence, assumptions and a confirming check.
- Schema v7: diagnosis log (symptom, hazard class, linked readings, alternative causes, next safe check, verified outcome) with a safety acknowledgement for mains, high-voltage and battery-pack equipment.
- report.py: engineering report as self-contained HTML (print to PDF) or Markdown; exports now include report.html and analysis.json.
- Analysis tab in the GUI. Fix: a refused diagnosis entry keeps its dialog open.
## 0.7.0 Alpha — M5 AI manager and proposals
- Schema v6: AI proposals (connection / identification / check) kept apart from the evidence graph until a person accepts or rejects them with a note; accepted connections are recorded with source "ai" as visual, inferred or unknown, never verified. Raw answers are kept with their SHA-256.
- Answer parser for the protocol's JSON contract: "verified" claims downgraded to inferred, unknown endpoints/components dropped and listed, duplicates skipped.
- Local AI manager: Ollama version and installed models (photo-capable flagged), model download through the local server.
- Optional cloud adapters: Anthropic Claude (official SDK; default claude-opus-5-5, effort high, refusal fallback on by default), OpenAI and Google Gemini (REST). Send preview bound to a digest, explicit consent, minimised project context, monthly cap on worst-case cost with a content-free spending ledger, keys in the OS credential store (keyring), environment variable or session only.
- Agent answers imported into the same review queue. Setup & Downloads shows Ollama and cloud AI status. New optional requirements-cloud.txt.
## 0.6.0 Alpha — M4 schematic, ERC and boardview
- Native editable KiCad 7+ schematic export (schematic.kicad_sch) from VERIFIED nets only: generic per-component symbols, net labels, unresolved pins left unconnected, unverified records listed on the sheet, deterministic UUIDs.
- KiCad round-trip check (kicad-cli netlist export compared with the verified graph); kicad-cli found on PATH or in the default Windows install folder.
- Engineering rule check (erc-report.json and Nets → ERC): supply-to-ground, joined pins of one part, high-resistance verified links, unresolved pins, unconfirmed identities.
- Boardview export (boardview.brd, text BRD for OpenBoardView) and import for comparison; unresolved pins get unique UNRESOLVED_ nets.
- Selecting a connection highlights its verified net on the photo. Fix: "MΩ" readings were scaled as kΩ.
- Setup & Downloads detects KiCad (kicad-cli version); CI installs KiCad on Linux and enforces the round-trip gate.
## 0.5.0 Alpha — M3 verification
- Schema v5: measurement power state, instrument, source and raw import data; resistance/continuity/diode/capacitance refused on a powered board; only unpowered readings can support verification; linked readings recorded in state history.
- Verify tab: prioritized queue (contradictions, visual, unknown, inferred, unresolved pins) with safe next checks.
- Visible-copper pad-to-pad candidates (source "vision", never verified automatically); synthetic benchmark.
- KiCad netlist import (s-expression and XML, bounded parsing) and comparison: precision, recall, false joins, splits.
- Instrument CSV/TSV import with staging and technician-assigned endpoints.
## 0.4.0 Alpha — M2 identification
- Offline knowledgebase: cited knowledge packs, datasheet PDF indexing, marking lookup with package/pin filters and OCR-confusion variants, cited pinouts with conflict detection, full-text search; references included in local AI prompts and agent handover.
- Schema v4: package, outline (bbox), candidate/confirmed identification with citations, pin names (shown with "?" until confirmed).
- Tesseract OCR pipeline with preprocessing variants, rotations and confidences; finds Tesseract in the default Windows install folder.
- Component detection proposals (classical baseline) with accept/ignore workflow; synthetic held-out benchmark script.
- Library tab, detection panel, pin names on canvas, Setup & Downloads shows Tesseract, pypdf and knowledgebase status.
## 0.3.0 Alpha — M1 board imaging and alignment
- Schema v3: landmarks, per-side calibration, registration and view settings (v1/v2 projects migrate automatically).
- Front/back registration (similarity/affine, auto mirror) with fit RMS, max and leave-one-out error in px and mm; per-landmark residuals; projected display of other-side parts.
- Two-point scale calibration; derived scale for the other side; cursor readout in mm.
- Per-side rotation (90° steps) and mirror view; viewport rendering for large photos; wheel zoom at cursor; right/middle-drag pan.
- Two-photo stitching (ORB + RANSAC homography) with automatic rejection of weak matches.
- Edit/rename/move components and pins; undo/redo with audit trail preserved.
- Fix: the demo board photo in 0.1.1/0.2.0 was a corrupt PNG. Replaced by a generated synthetic two-sided board with ground truth (scripts/make_demo_board.py).
## 0.2.0 Alpha — M0 gate and data-model foundation
- Project schema v2 with automatic v1 migration, connection ids, source and history, measurement ids, image SHA-256 metadata and audit trail.
- New "unknown / inconclusive" evidence class; connectivity report (JSON and in-app) lists verified nets, each unverified class and unresolved endpoints separately.
- AI/imported proposals cannot be recorded as verified; explicit evidence-backed reclassification dialog.
- Atomic save/export, overwrite confirmation, bounded project load, source-image change warning on open.
- Local AI adapter restricted to loopback endpoints; mocked Ollama tests.
- GUI smoke tests; CI runs them on Windows and on Linux under Xvfb.
## 0.1.1 Alpha
- Public source import and in-app Setup & Downloads, official links, installed-tool checks and local AI configuration instructions.
- MIT licence, contribution/security docs, cross-platform test workflow and development checkpoint.
- Existing evidence graph, manual annotation, OCR, candidate preview and local agent features retained.
## 0.1.0 Alpha
- Initial desktop prototype; six core tests and Linux GUI smoke reported passing. Windows, real-board accuracy, live Ollama and KiCad import unverified.
