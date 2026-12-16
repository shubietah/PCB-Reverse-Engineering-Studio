# Verification workflow (M3)

Studio never turns a photo, an AI answer or an algorithm result into verified connectivity. This page describes how candidates move to **verified (electrical)** and how to check a reconstruction against an independent CAD netlist.

## 1. Collect candidates
- **Manual**: Nets → Add connection (visual, inferred or unknown).
- **Visible copper** (Nets → Find visible copper links): on the current side, finds pads whose neighbourhoods touch the same continuous copper region seen through the solder mask. Needs located pins; component outlines (from detection or editing) keep a part's own pins apart. Results are added only after you confirm, as `visual` records with source `vision` and the algorithm name, photo hash and region size as evidence. Limits: surface only (no inner layers, no paths under parts, no via jumps to the other side); silkscreen across a trace is bridged only if thin; measured on synthetic boards only (held-out precision 0.95, recall 0.82, `scripts/benchmark_copper.py`).

## 2. Work the queue (Verify tab)
Order: contradictions first, then visual, unknown and inferred records (AI/vision records after manual ones of the same class), then located pins with no records. Each item shows the existing readings and a safe next check from the engineering protocol.

## 3. Record measurements safely
- Every reading stores mode, value, unit, **power state** (unpowered / powered / unknown), instrument and conditions.
- Resistance, continuity, diode and capacitance readings are refused when the power state is "powered": they are invalid on a live circuit and can damage the meter or board.
- Older projects migrate with power state "unknown"; the app does not guess it from free text.
- **Instrument import** (Measurements → Import instrument CSV): reads CSV/TSV exports (comma/semicolon/tab, decimal comma, English/German/French/Spanish headers, overload markers skipped, never turned into zero). Instruments do not know where you probed, so each reading is staged and you assign endpoints and power state before it becomes a record. The file's SHA-256, row number and raw text are kept.

## 4. Promote with evidence (verification policy, v0.12)
Change evidence state requires written evidence. Moving a link to **verified (electrical)** goes through one policy (`pcb_studio/verification.py`), the same in the desktop app, the web UI and scripts:

| Basis | Required |
|---|---|
| Measurement | One or more readings between exactly the link's two pins, **unpowered**, in resistance or continuity mode with an ohm unit; ≤ 1 Ω accepted; 1–10 Ω, or a continuity tone without a value, only with a written **reviewed exception**; above 10 Ω never. Plus the confirmation that you inspected the copper path and it does not pass through a component (zero-ohm link, fuse, inductor, ferrite, resistor). |
| Documentation | A precise reference to an authoritative source (authorized CAD netlist, manufacturer schematic: document, revision, page or file hash). |
| Both | A named reviewer and a justification. |

Refused: diode, voltage, current, frequency or capacitance readings; readings with power state powered or unknown; readings whose unit does not fit the mode; and any case where another unpowered reading between the same pins shows an open circuit (re-measure, or retract the wrong reading with a reason).

The record is stored with the link and re-checked on every load and save. If a supporting reading is retracted or edited, or the file was edited by hand, the link is **quarantined**: it keeps its history, leaves the verified nets and exports, and appears first in the Verify queue until you re-verify or reclassify it. Projects from v0.11 or earlier open normally with their verified links quarantined, because they have no structured record. An unpowered open reading between two pins of one verified net is a contradiction: exports stop until it is resolved.

The thresholds are engineering defaults, not universal truths: lead resistance, meter range and trace geometry matter. That is why the 1–10 Ω band needs a written exception instead of a silent pass, and why ERC lists every link verified by exception.

## 5. Compare with an independent CAD netlist
Nets → Compare with CAD netlist accepts KiCad netlists (s-expression `.net` or XML). Studio scores only the verified graph:
- pairwise **precision** (verified same-net pin pairs that CAD agrees with) and **recall**;
- **false joins**: a verified net that merges pins CAD keeps apart. Treat any false join as a measurement error to investigate;
- **splits**: CAD nets not yet fully verified;
- pins missing on either side.
The comparison is logged in the audit trail with the netlist's hash; the full report can be saved as JSON. `examples/demo_board/demo-cad.net` is a synthetic fixture for trying this.
