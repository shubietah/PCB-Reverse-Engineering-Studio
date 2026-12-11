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

Improve validation, bounded I/O, atomic export, overwrite confirmations, worker cancellation, source image hashes, schema migrations and audit trails. Never claim hidden multilayer connectivity from photos. Add real GUI and mocked AI tests. No production-ready claim until independent review.
