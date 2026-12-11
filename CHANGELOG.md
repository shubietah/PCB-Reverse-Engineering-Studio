# Changelog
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
