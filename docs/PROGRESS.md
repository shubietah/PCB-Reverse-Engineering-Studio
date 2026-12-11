# Development checkpoint

Each agent records commit/PR, test command, result, fixture provenance, known limitations and next tasks here. Do not claim completion of a gate without evidence.

## Milestone status

| Phase | Status | Evidence |
|---|---|---|
| M0 Alpha prototype + setup screen | **Gate met in CI (pending merge)** | Core, mocked-AI and GUI smoke tests on Windows and Linux (Xvfb), Python 3.11/3.12 — see TEST_RESULTS.txt and the PR's Actions run |
| M1 Professional UI, registration, calibration, undo/redo | Next | — |
| M2–M9 | Not started | — |

## Checkpoint log

### 2026-12-11 — v0.2.0 Alpha: M0 gate and schema v2 (branch m0-foundation-schema-v2)
- Baseline before change: 6/6 v0.1.1 core tests pass locally (Python 3.12); GitHub Actions run 48797416968 on main passed core tests on Windows + Linux.
- Added: schema v2 + v1 migration, connection ids/source/history, `unknown` evidence class, connectivity report, AI/import proposals cannot be created verified, explicit evidence-required reclassification, image SHA-256 + change detection, audit trail, atomic save/export, overwrite confirmation, bounded load, loopback-only AI endpoint check.
- Tests: 21 pass (`PCB_STUDIO_REQUIRE_GUI=1 xvfb-run -a python -m unittest discover -s tests -v`). New: tests/test_schema.py (10), tests/test_ai_mock.py (3), tests/test_gui_smoke.py (2).
- Fixtures: examples/demo_board is the original synthetic fixture (schema v1 on disk; it is migrated in memory by the tests to prove v1 compatibility).
- Limitations: no real-board validation; GUI test is smoke level (open, render, list, export; Setup window opens); live Ollama and Tesseract not exercised.
- Next: M1 — view rotation/mirror, front/back landmark registration with quantified residual error, scale calibration, undo/redo, editable annotations, tiled rendering for large photos.
