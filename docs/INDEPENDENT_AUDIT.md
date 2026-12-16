# Independent assessment — finding register and traceability (v0.12)

Source: "PCB Studio — Technical assessment & AI implementation specification", baseline v0.11.0 Alpha, 16 December 2026 (static review; no execution by the assessor).
Implementation baseline: `main` at `6baf0a3` (v0.11.0). Baseline suite before any change: **138 tests, 138 passed, 0 skipped** (Python 3.12.3, Ubuntu 24.04 container, Xvfb, KiCad 7.0.11, Tesseract present).

Each finding was first reproduced against the baseline with a minimal script (`tests/test_v012_integrity.py` now holds the regression versions). The reproduction output is quoted in [reports/v0.12-integrity-report.md](reports/v0.12-integrity-report.md).

| ID | Finding (assessor's wording, shortened) | Reproduced on 6baf0a3? | Fix (where) | Regression tests | Status |
|---|---|---|---|---|---|
| F01 | Weak electrical verification: prose-only verified links, unconstrained mode/value, high resistance only a warning, false joins propagate | **Yes** — prose-only link verified; 4.7 kΩ reading accepted; diode-mode reading accepted; resistance in volts accepted; transitive merge despite a 1 MΩ open reading | `pcb_studio/verification.py` (policy), `core.set_connection_state`, `core.add_measurement` unit checks, `core.graph` open-reading contradiction, `core.retract_measurement`; desktop dialog, web form | `F01VerificationGate` (10 tests), `test_m3`, `test_m4.Erc`, GUI `test_verification_dialog_enforces_policy_and_retraction_quarantines`, web `EvidenceRules` | Fixed |
| F02 | Artificial boardview locations; back parts omitted silently; parser numbers pins by order; caller discards metadata | **Yes** — unlocated pins written at invented offsets from the part centre; `A1,B2,7` re-imported as `1,2,3`; omission notes not in any exported file | `pcb_studio/boardview.py` (plan/omit, `complete`/`incomplete` modes, `boardview-manifest.json` with original pin ids, frame, calibration, registration error, photo hash); `core.export` writes the manifest | `F02Boardview` (4 tests), `test_m4.Boardview` | Fixed; OpenBoardView itself not run (see limitations) |
| F03 | Evidence history validation: non-manual electrical records accepted if history is non-empty; no transition or reference validation | **Yes** — dangling measurement reference, broken history chain on an AI record, duplicate measurement ids all accepted | `core._check_history`, `core.validate` (re-checks every verification record on load/save; quarantine), migration 7→8 | `F03EvidenceHistory` (4 tests, 18 sub-cases) | Fixed |
| F04 | Cloud consent compares supplied digest with stored digest instead of recomputing | **Yes** — question text and model changed after preview were still sent | `cloud.request_digest` recomputed in `send()` from the exact request incl. decoded image bytes; frozen deep copy is what the sender receives | `F04Consent` (9 mutation sub-cases) | Fixed |
| F05 | Concurrent saves: revision checks are not cross-process compare-and-swap | **Yes** — `core.save` had no expected-revision check; with 4 synchronized writers × 8 saves only **8 of 32** updates survived | `pcb_studio/locking.py` (flock / msvcrt), `core.save(expected_revision=…)` under the lock, `core.load_with_revision`, web action CAS, desktop conflict dialog (replace / keep a copy and reload / cancel), `.bak` + stale-temp cleanup | `F05ConcurrentSaves` (4 tests incl. multi-process race, 32/32 kept), GUI save-conflict test | Fixed |
| F06 | Spending cap is an estimate; ledger updates may race; prices not validated | **Yes** — NaN price bypassed the cap; editing `max_cost_usd` in the preview bypassed it; two senders lost a ledger entry | `cloud.money()` finite/non-negative checks, worst case recomputed in `send()`, reservation and reconciliation under a file lock, missing usage keeps the worst case, `save_settings` never overwrites the ledger, labels "local estimate" | `F06Ledger` (6 tests incl. 3-process race for the last budget) | Fixed (provider-side limits remain the user's responsibility) |
| F07 | Export and release quality: generic symbols, single sheet, non-atomic bundle, README vs. releases, installer verification | **Partly** — files were written one by one (confirmed); README promised installers on releases while none is published (confirmed: no releases or tags on GitHub); generic symbols and single sheet confirmed by inspection | Staged bundle + `export-manifest.json` (checksums, revision, counts, audit outcome) + `export-audit.json`; `core.verify_export`; README corrected; build workflow creates draft **pre-releases** only, plus SBOMs | `F07ExportBundle` (3 tests incl. kicad-cli round trip with alphanumeric pins) | Bundle/README fixed. Professional symbols, hierarchical sheets: v0.14 |

Additional checks listed by the assessor as "not confirmed vulnerabilities":

| Item | Result in v0.12 |
|---|---|
| Browser input typing | Fixed: web actions refuse lists/objects where strings are expected (`measurement_ids` must be a list of strings; booleans must be booleans) — `test_m9` |
| Dependency vulnerabilities | New non-gating `dependency-audit` CI job (pip-audit 2.10.1) on runtime and build requirements |
| SBOM | CycloneDX SBOM of each build environment attached to build artifacts (`sbom-linux.cdx.json`, `sbom-windows.cdx.json`) |
| Project path/symlink containment, PDF/image resource limits, malformed JSON, secrets storage, data retention, local-only binding | Not changed in v0.12; existing controls documented in SECURITY.md and docs/WEB.md. Open review items for v0.13+ |

## Rules that now hold (and where they are enforced)

1. Nothing but `core.set_connection_state(..., 'electrical', ...)` can create verified connectivity, and it only succeeds through `verification.build_record()`.
2. AI, import and vision records can never start verified; when a person verifies one, the same evidence rules apply as for manual records.
3. Every load and save re-checks every verified link; a record whose evidence no longer holds is quarantined (kept, logged, shown first in the Verify queue, excluded from nets and exports). Legacy (schema ≤ 7) verified links are quarantined, never silently promoted.
4. An unpowered open reading between two members of one verified net blocks graph-based exports until it is resolved.
5. Exports never contain invented pin positions or renumbered pins; omissions are declared.
6. Every save to a project folder is compare-and-swap under an OS lock shared by the desktop app, the web UI and scripts.
7. The local audit trail is an audit log, not tamper-proof certification: someone who edits project.json by hand can rewrite it. What v0.12 guarantees is that an edit which breaks the evidence chain is detected or quarantined, not that every edit is detectable.
