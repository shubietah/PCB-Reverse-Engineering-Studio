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

## 4. Promote with evidence
Change evidence state requires written evidence; you can link supporting readings between the same two endpoints. Only readings taken unpowered can support a verified link. A low reading through a component, inductor or zero-ohm link is not direct copper; inspect the path too.

## 5. Compare with an independent CAD netlist
Nets → Compare with CAD netlist accepts KiCad netlists (s-expression `.net` or XML). Studio scores only the verified graph:
- pairwise **precision** (verified same-net pin pairs that CAD agrees with) and **recall**;
- **false joins**: a verified net that merges pins CAD keeps apart. Treat any false join as a measurement error to investigate;
- **splits**: CAD nets not yet fully verified;
- pins missing on either side.
The comparison is logged in the audit trail with the netlist's hash; the full report can be saved as JSON. `examples/demo_board/demo-cad.net` is a synthetic fixture for trying this.
