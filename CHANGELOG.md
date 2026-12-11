# Changelog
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
