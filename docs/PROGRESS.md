# Development checkpoint

Each agent records commit/PR, test command, result, fixture provenance, known limitations and next tasks here. Do not claim completion of a gate without evidence.

## Milestone status

| Phase | Status | Evidence |
|---|---|---|
| M0 Alpha prototype + setup screen | **Gate met in CI (pending merge)** | Core, mocked-AI and GUI smoke tests on Windows and Linux (Xvfb), Python 3.11/3.12 — see TEST_RESULTS.txt and the PR's Actions run |
| M1 Professional UI, registration, calibration, undo/redo | **Implemented; gate partly met** | Alignment error quantified on synthetic ground truth (TEST_RESULTS.txt). Real two-sided board validation still required |
| M2 Component library, OCR, detection | **Implemented; gate met on synthetic data only** | Held-out synthetic precision 0.79 / recall 0.83; every knowledgebase fact cited; no automatic verified merges (identification never touches connectivity). Real-board benchmark outstanding |
| M3 Traces, pads, vias, verification queue, instrument import | **Implemented; gate met on synthetic data / fixtures** | CAD comparison tool with precision/recall/false joins; safe measurement records enforced in the data model. Real KiCad project comparison outstanding |
| M4 Native KiCad schematic, ERC, boardview | **Implemented; gate met on synthetic boards with KiCad 7.0.11** | kicad-cli re-reads the generated schematic and its netlist equals the verified graph (demo board + test boards; enforced in Linux CI). Cross-probing with KiCad itself and real-board schematics outstanding |
| M5 Local AI manager, structured proposals, optional cloud adapters | **Implemented; gate met with mocked providers** | Offline: everything except the explicit cloud send works without network; send preview + digest-bound consent enforced in code; keys never on disk (tests check the settings file); cap enforced before any request. Live provider calls not exercised |
| M6 Functional circuit analysis, diagnosis, reports | **Implemented; expert review outstanding** | Assumptions and safety gates enforced in the data model and stated in every hypothesis; analysis uses verified links only (tested); report has an independent-review block. The gate's expert review of real analyses has not happened. PDF via browser print, no Word export, no SPICE |
| M7 Training studio, datasets, local model versioning | **Implemented; gate met on synthetic data** | Held-out benchmark by board family with baseline comparison; licences mandatory and recorded through dataset → model; activation gate and rollback tested. No real labelled boards yet; no neural-network training or ONNX runtime |
| M8 Windows installer, Linux package | **Implemented; gate met in CI** | GitHub Actions run 48817883837: Windows installer and Linux packages built, second Linux build byte-identical, install + self-test + GUI smoke + uninstall passed on clean Ubuntu 22.04, Ubuntu 24.04, Debian 12 containers and a fresh Windows runner. Physical Windows desktops, ARM and code signing outstanding |
| M9 Optional web port (owner approved: local-only web UI) | **Implemented; gate met for the approved scope** | Owner approval recorded 2026-12-11. No private data publication: loopback-only bind enforced, token + Host/Origin checks, strict CSP, no outbound requests (13 security/API tests). Shared schema (v7 unchanged) and versioned API v1 over the same core. Hosted/multi-user deployment not built |
| v0.12 Engineering integrity (independent assessment F01–F07) | **Implemented; gate met in tests, real-board confirmation pending** | 17 baseline defects reproduced and fixed; 36 new regression tests incl. multi-process save/budget races; 174/174 pass with GUI and KiCad (TEST_RESULTS.txt); export audit + manifest; docs/INDEPENDENT_AUDIT.md. OpenBoardView and real boards not run |

## Checkpoint log

### 2026-12-11 — v0.2.0 Alpha: M0 gate and schema v2 (branch m0-foundation-schema-v2)
- Baseline before change: 6/6 v0.1.1 core tests pass locally (Python 3.12); GitHub Actions run 48797416968 on main passed core tests on Windows + Linux.
- Added: schema v2 + v1 migration, connection ids/source/history, `unknown` evidence class, connectivity report, AI/import proposals cannot be created verified, explicit evidence-required reclassification, image SHA-256 + change detection, audit trail, atomic save/export, overwrite confirmation, bounded load, loopback-only AI endpoint check.
- Tests: 21 pass (`PCB_STUDIO_REQUIRE_GUI=1 xvfb-run -a python -m unittest discover -s tests -v`). New: tests/test_schema.py (10), tests/test_ai_mock.py (3), tests/test_gui_smoke.py (2).
- Fixtures: examples/demo_board is the original synthetic fixture (schema v1 on disk; it is migrated in memory by the tests to prove v1 compatibility).
- Limitations: no real-board validation; GUI test is smoke level (open, render, list, export; Setup window opens); live Ollama and Tesseract not exercised.
- Next: M1 — view rotation/mirror, front/back landmark registration with quantified residual error, scale calibration, undo/redo, editable annotations, tiled rendering for large photos.

### 2026-12-11 — v0.3.0 Alpha: M1 imaging and alignment (branch m1-registration-calibration-undo, stacked on M0)
- Added: schema v3 (landmarks, calibration, registration, view), geometry.py (similarity/affine fit, leave-one-out error, view transforms), history.py (undo/redo preserving audit), vision.py (two-photo stitching with rejection), GUI rewrite for readability: rotation/mirror, viewport rendering, wheel zoom at cursor, Alignment tab, calibration mode, projected other-side parts, component edit/move, evidence-class line legend.
- Fixed: examples/demo_board/front.png in main was a corrupt PNG (Pillow: "unrecognized data stream"); the v0.1/v0.2 GUI masked the failure. Replaced by a generated synthetic two-sided board + ground truth (scripts/make_demo_board.py). The original v1 project file is kept as tests/fixtures/v1_project.json for migration tests.
- Tests: 40 pass. New: test_geometry (6), test_m1 (9), test_vision (2), extended GUI smoke (4).
- Fixtures: all synthetic and generated by scripts in this repo.
- Limitations: no real board yet; stitching handles two photos at a time and assumes a flat board; registration is global (no local warping for lens distortion); view rotation is 90° steps only (registration handles arbitrary angles).
- Next: real two-sided board validation when an authorized board photo pair is available; M2 local component/marking/pinout library, OCR pipeline and detection hooks.

### 2026-12-11 — v0.4.0 Alpha: M2 identification (branch m2-knowledgebase-ocr-detection, stacked on M1)
- Added: knowledge.py (offline SQLite/FTS5 knowledgebase, cited packs, PDF indexing), ocr.py (Tesseract variants/rotations/confidence), detect.py (classical proposal baseline + IoU metrics), synthetic.py (procedural boards with ground truth), schema v4 identification/pin names/bbox, Library tab, detection panel, KB references in AI prompts and handover, docs/KNOWLEDGEBASE.md, Setup & Downloads status for Tesseract/pypdf/knowledgebase, CI installs Tesseract on Linux and runs the detection benchmark.
- Tests: 58 pass. New: test_knowledge (11), test_ocr_detect (5), GUI library + detection flows (2).
- Fixtures: examples/knowledge/example-pack.json is fictional; synthetic boards generated from seeds.
- Limitations: detection baseline misses round parts and mask-coloured parts; no trained model yet; OCR accuracy on real markings unknown; no bundled real marking data (by design: licensing).
- Next: M3 visible trace/pad/via extraction, verification queue, instrument CSV import.

### 2026-12-11 — v0.5.0 Alpha: M3 verification (branch m3-copper-verification-instruments, stacked on M2)
- Added: schema v5 (measurement power state/instrument/source/raw), verification queue + Verify tab, copper.py (surface-copper candidates) with synthetic routed boards (no same-layer crossings; hidden-layer routes excluded from visible truth), netlist.py (KiCad s-expr/XML, comparison), instruments.py (CSV/TSV), docs/VERIFICATION.md, CI copper benchmark.
- Tests: 70 pass. New: test_m3 (10), GUI queue/CAD compare and copper candidates (2).
- Limitations: copper candidates are surface-only and synthetic-validated; vendor-specific instrument formats beyond generic CSV untested; vias are not followed across sides yet.
- Next: M4 — native editable KiCad schematic export with generic symbols and verified nets, ERC-style checks, boardview export/import.

### 2026-12-11 — v0.6.0 Alpha: M4 schematic, ERC, boardview (branch m4-kicad-schematic-boardview, stacked on M3)
- Added: kicad_sch.py (KiCad 7 schematic writer, kicad-cli round trip, netlist equality), boardview.py (text BRD export/import), core.erc() and erc-report.json, GUI: ERC window, KiCad round-trip check, boardview comparison, verified-net highlight; Setup & Downloads KiCad status; CI installs KiCad 7 on Linux (Python 3.12 job) and runs the round-trip gate with PCB_STUDIO_REQUIRE_KICAD=1.
- Tests: 85 pass. New: test_m4 (14), GUI ERC/boardview/KiCad round trip (1).
- Gate evidence: kicad-cli 7.0.11 `sch export netlist` of the generated schematic equals core.graph() for the demo board and the M4 test board; boardview round trip has precision/recall 1.0 and no false joins.
- Limitations: generic symbols only (no KiCad library symbol or footprint mapping); layout is a simple grid, not a functional schematic arrangement; BRD pin numbers are file order; binary/encrypted boardview formats not supported; no live cross-probe with KiCad/OpenBoardView (highlighting is inside Studio only); KiCad 8/9 not yet tested.
- Next: M5 — local AI manager, structured AI proposals with an approval queue, optional cloud adapters with explicit consent, send preview, cost caps and OS credential storage.

### 2026-12-11 — v0.7.0 Alpha: M5 AI manager and proposals (branch m5-ai-manager-proposals, stacked on M4)
- Added: schema v6 proposals and decide_proposal, proposals.py (answer parser), local model manager in ai.py, cloud.py (Claude via official SDK, OpenAI, Gemini; preview/consent/cap/keyring), GUI review queue, cloud preview and settings dialogs, Setup & Downloads status, requirements-cloud.txt, docs/SETUP.md "Cloud AI".
- Tests: 97 pass. New: test_m5 (11, mocked Ollama/Anthropic/OpenAI/Gemini servers on loopback), GUI proposal review + cloud preview (1); migration test extended to schema 6.
- Limitations: no live call to any cloud provider was made (no keys in CI, by design); OpenAI/Gemini request shapes follow their public REST APIs but are verified only against mocks; token estimate is a conservative character count, not the provider's tokenizer; the cap is per user per month on this computer; no automatic retrieval beyond the cited knowledgebase references already in M2.
- Next: M6 — functional circuit analysis (power tree, rails, blocks from verified topology), diagnosis notes with safety gates, report export.

### 2026-12-11 — v0.8.0 Alpha: M6 analysis and reports (branch m6-circuit-analysis-reports, stacked on M5)
- Added: analysis.py, report.py, schema v7 diagnosis log with hazard gate, Analysis tab, report.html + analysis.json in exports.
- Tests: 105 pass. New: test_m6 (8: synthetic adjustable-LDO circuit with decoupling, feedback divider and pull-up; candidate vs confirmed names; inferred links ignored; incomplete stage; contradiction stop; diagnosis gate/outcome; HTML/Markdown report escaping and sections), GUI analysis/diagnosis/report (1).
- Limitations: block recognition covers only simple two-pin patterns; resistor values come only from explicit markings (EIA codes not decoded); no regulator equations without an exact datasheet value; no Word export (print the HTML to PDF instead); optional SPICE not implemented; needs expert review on real boards.
- Next: M7 — training studio: labelled datasets from accepted annotations, dataset licences, local model registry with versioning and rollback, held-out benchmarks.

### 2026-12-11 — v0.9.0 Alpha: M7 training studio (branch m7-training-studio, stacked on M6)
- Added: training.py (datasets, licences, family split, COCO, detector tuning, registry with activation gate and rollback), Tools → Training studio window, Detect uses the active version, AI_TRAINING_PLAN status notes.
- Tests: 112 pass. New: test_m7 (6: family split, dataset build from projects with licence/source/family checks, changed photo and contradiction refused, tamper and leakage detection, tune → register → activate → override → rollback, weight-file hash verification), GUI dataset build + activation (1).
- Example (synthetic, 5 families × 4 boards, seed-generated): tuned parameters reached held-out test F1 0.973 vs 0.924 for the baseline on the same split. Synthetic numbers only.
- Limitations: tuning covers the classical detector's parameters only; no PyTorch training, ONNX inference or LLM fine-tuning in-app (datasets export COCO for external tools); no real labelled dataset exists yet.
- Next: M8 — Windows installer and Linux package with reproducible build runners.

### 2026-12-11 — v0.10.0 Alpha: M8 installers and packages (branch m8-installers-packaging, stacked on M7)
- Added: cli.py (--version, --selftest, --gui-smoke), resources.py (bundle-aware doc lookup), packaging/ (PyInstaller spec, build.py, icon, Inno Setup script), requirements-build.txt (pinned PyInstaller), .github/workflows/build.yml (build + clean-machine install/uninstall + draft release on tags), docs/BUILDING.md, installation type in Setup & Downloads.
- Tests: 123 pass. New: test_m8 (11: resource lookup in source and frozen layouts, --version, self-test pass and failure, python -m entry point, GUI smoke subprocess, spec/installer/build-pin checks, setup report).
- Manual evidence (Ubuntu 24.04 container, Python 3.12.3): Linux build 284 MB, tar.gz 123 MB, .deb 127 MB; frozen self-test passes; `dpkg -i` then `pcb-studio-cli --selftest` under an empty environment and `pcb-studio --gui-smoke` under Xvfb pass; `dpkg -r` removes it. Two builds with the same SOURCE_DATE_EPOCH gave identical SHA-256 for both packages (after normalising base_library.zip).
- Limitations: installers unsigned; no auto-update; x64 only; Windows installer not reproducible byte-for-byte; Windows install tested only on CI runners; clean-distribution installs verified in CI (run 48817883837), not on physical machines.
- Next: M9 web reuse — waiting for the owner's approval.

### 2026-12-11 — v0.10.0 Alpha merged and tagged for release
- PRs #1–#9 (M0–M8) merged into main in order after green CI. The owner publishes the v0.10.0 pre-release (this agent cannot create tags or releases). Real-board testing is pending; the owner will run it.

### 2026-12-11 — v0.11.0 Alpha: M9 local-only web UI (branch m9-local-web-ui, on main)
- Owner approval: decision recorded 2026-12-11, scope "local-only web UI" (served from the user's own machine; no hosted or multi-user service).
- Added: web.py (loopback-only server, API v1, token/Host/Origin checks, bounded JSON, revision conflicts, child-process launch for the desktop), pcb_studio/webui/ (HTML/CSS/JS, no external assets), `--web` CLI, Tools → Open in browser, core.file_revision() plus a desktop save warning when the file changed elsewhere, web check in `--selftest`, web UI bundled in installers, docs/WEB.md.
- Tests: 138 pass. New: test_m9 (13: loopback-only, token, Host/Origin, CSP and no-innerHTML, path traversal, bounded bodies, evidence rules through the API, AI proposal stays a candidate, stale revision changes nothing, analysis/report/export, overlay, API description, single-project folder), GUI (2: desktop save refuses to silently replace external changes; desktop launches the web UI process and it serves the project).
- Manual evidence: headless Chromium against the source server loaded the page, added a connection, ran the analysis and switched sides with no console errors; against the installed 0.11.0 .deb it loaded the page and added a connection; frozen self-test includes the web check.
- Limitations: browser covers review and verification work only (no photo import, registration, calibration, detection, OCR, knowledgebase, AI requests, training or undo in the browser); one user on one machine; no hosted deployment.
- Next: owner's real-board validation (M1–M3 gates), expert review of M6 analyses, code signing, then a beta.

### 2026-12-16 — v0.12.0 Alpha: engineering integrity (branch claude/project-thread-faj17t, on main 6baf0a3)
- Source: independent assessment (baseline v0.11.0), findings F01–F07. Baseline suite 138/138; all 17 reproduction checks for F01–F06 confirmed on the baseline before any fix (TEST_RESULTS.txt).
- Added: verification.py (single verification policy), schema 8 (verification records, quarantine, reading retraction; legacy verified links quarantined), history/reference validation on every load/save, open-reading contradictions, locking.py + compare-and-swap saves (web and desktop), boardview manifest without invented positions, cloud digest recomputation + locked ledger, staged export bundle with export-audit.json and export-manifest.json, fixtures.py + scripts/real_board_fixture.py, extended detector benchmark, docs/INDEPENDENT_AUDIT.md, docs/VALIDATION_PLAN.md, docs/reports/v0.12-integrity-report.md; CI: self-test, repeated race tests, pip-audit, SBOMs, more install targets, pre-release-only drafts.
- Tests: 174 pass, 0 skipped (36 new). Frozen Linux build, .deb install/self-test/GUI/removal and a headless browser check passed locally.
- Limitations: no real board, OpenBoardView not run, generic KiCad symbols and single sheet (v0.14), thresholds are engineering defaults, audit trail is not tamper-proof, cloud cap is a local estimate, live AI providers untested.
- Next: owner supplies the first five simple boards for docs/VALIDATION_PLAN.md; then v0.13 vision work measured against docs/benchmarks/detector-baseline-synthetic-v0.12.json and real fixtures.
