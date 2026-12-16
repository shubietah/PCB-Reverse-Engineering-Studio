# Development roadmap
Windows/Linux first, future web port only by owner decision. Keep the core independent from GUI. Use authorized boards and preserve evidence. Record progress in docs/PROGRESS.md; tests and acceptance gates before release.

| Phase | Deliverable | Gate |
|---|---|---|
| M0 | Alpha prototype and setup screen | Core tests, GUI smoke on both platforms |
| M1 | Professional UI, tiled images, registration, landmarks, mirror/rotation, scale, stitching, editable annotations, undo/redo | Quantified alignment error, real two-sided board |
| M2 | Local marking, datasheet, pinout and symbol library; OCR and component detection | Held-out precision/recall, evidence sources, no automatic verified merges |
| M3 | Visible traces, pads, vias, graph verification queue, instrument import | Independent CAD comparison; safe measurement records |
| M4 | Editable native KiCad schematic, verified symbols/pins, ERC, boardview export/import and cross-probe | Actual KiCad round-trip, netlist equality |
| M5 | Local AI manager, retrieval, structured proposals, approval; optional direct OpenAI/Claude/Gemini adapters, cost caps and OS credential storage | Offline test, explicit external send preview, no secrets |
| M6 | Functional circuit analysis, power sequences, diagnosis, PDF/Word reports, optional SPICE | Expert review, assumptions and safety gates |
| M7 | Training studio, labelled datasets, local model versioning and rollback | Held-out benchmarks and licences |
| M8 | Windows installer and Linux package with native build runners | Clean-machine install, hardware matrix, reproducibility |
| M9 | Optional web port with shared schema and APIs | Separate owner approval, no private data publication |

## After M9: integrity first, then capability (from the independent assessment, December 2026)
Versions and targets are proposed, not fixed deadlines. No milestone may bypass an integrity gate to add features. Real-board dataset preparation runs in parallel with v0.12 (docs/VALIDATION_PLAN.md).

| Version | Scope | Exit gate | Status |
|---|---|---|---|
| v0.12 Integrity | F01–F07: verification gate, history validation and quarantine, boardview honesty and pin identity, cross-process locking, cloud consent and ledger, audited export bundle | No known critical integrity defect; negative and race tests pass | **Implemented** (docs/INDEPENDENT_AUDIT.md); real-board confirmation pending |
| v0.13 Vision | Real-image capture pipeline, tiled detection, OCR comparison (Tesseract/PaddleOCR), pad/via candidates | Comparison against the v0.12 baseline benchmark (docs/benchmarks/) on real boards | Not started: waits for the first real fixtures |
| v0.14 Exports | Standard KiCad symbols for verified identities, hierarchical sheets/layout, cross-probing, OpenBoardView validation | Net equivalence + exact pin mapping on real fixtures | Not started |
| v0.15 AI | Local retrieval, device profiles, authenticated external server mode, live opt-in adapters, reviewed learning | Offline-first; consent and budget tests; no AI-created verified links | Not started |
| v0.16 Validation | 50-board library with independent ground truth | Measured performance and limitations per category | Not started |
| v0.17 UX | Guided workspace, setup wizard, accessibility, functional parity | Parity tests with the existing UI | Not started |
| v1.0 | All applicable gates passed; signed/checksummed artifacts; maintenance plan | Owner approval | Not started |

Improve validation, bounded I/O, atomic export, overwrite confirmations, worker cancellation, source image hashes, schema migrations and audit trails. Never claim hidden multilayer connectivity from photos. Add real GUI and mocked AI tests. No production-ready claim until independent review.
