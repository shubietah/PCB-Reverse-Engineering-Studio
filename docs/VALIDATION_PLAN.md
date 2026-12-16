# Real-board validation plan and dataset specification

Status: **procedure ready, no real board validated yet.** Every accuracy number published so far comes from synthetic boards. This plan says how real boards are captured, how independent ground truth is made, how Studio is scored against it, and which gates a release must pass. The physical gate needs owner-supplied boards and a qualified person to review the measurements.

## 1. Principles

- Use only boards, photos, CAD data and datasheets you own or are licensed to use. Record the licence and whether the fixture may ever be shared. Private fixtures never go into this repository.
- Ground truth must be **independent of Studio**: an authorised CAD export (netlist + placement) or a netlist measured and reviewed without Studio. Studio output is never ground truth.
- Complex boards are only partly observable from outside. Coverage (how much was resolved) and accuracy (how much of what was resolved is right) are reported separately. Unknown, unresolved or quarantined links count as **not found**, never as correct.
- A skipped test is not a passed test. Record skips with their reason.

## 2. Library composition (target 50 boards)

| Category | Target | First wave |
|---|---|---|
| simple-2-layer (known connectivity: hobby/dev boards with published or authorised CAD) | 10 | **5 boards first** |
| ecu (automotive) | 10 | after the first wave passes |
| laptop | 10 | |
| mobile | 10 | |
| industrial | 10 | |

Each board belongs to a **family** (same design and revision). Splits are assigned per family (train / val / test ≈ 70 / 10 / 20) so the same design never appears in two splits. Duplicate photos of one board stay in its family.

## 3. Capture procedure (per board)

1. Clean and dry the board. Note its condition (coating, rework, damage). Unpowered and discharged; batteries removed.
2. Front and back, perpendicular, whole board in frame, at the highest resolution available (≥ 24 MP recommended), on a matte non-reflective background, diffuse light from two or more sides. Avoid glare on solder mask and IC tops; take a second set with light from a different angle if glare remains.
3. Put a scale reference in the frame (steel rule or a caliper-measured feature distance) and record its value.
4. Close-ups of every IC marking and of fine-pitch areas; record the macro lens or distance.
5. Record camera, lens, focal length, lighting, and whether lens correction was applied. Do not edit the photos (no cropping, perspective correction or sharpening) beyond what the camera does; keep originals.
6. Compute the SHA-256 of every photo and enter it in `fixture.json`.

## 4. Ground truth (independent of Studio)

- **Authorised CAD**: export the netlist (KiCad `.net` s-expression/XML, or JSON `{net: ["REF:PIN", ...]}`) and the component list with pin identifiers exactly as on the CAD footprint (alphanumeric pins such as `A1`, `GND`, `EP` are kept as they are).
- **Independent measurement** (when no CAD exists): one person measures pin-to-pin continuity unpowered, recording instrument, range, lead resistance and every reading in `truth/measurements.csv`; a second person reviews a sample. Use the same thresholds as Studio's verification policy (≤ 1 Ω direct, 1–10 Ω only with a written exception) and note paths through components (zero-ohm links, fuses, inductors) as separate nets.
- `truth/components.json`: `[{ref, kind, marking, package, side, pins: {pin: [x_px, y_px] | null}, bbox_px}]` with pin coordinates in the **original photo pixels**, located by hand at the pad centre. `null` means not located, never estimated.
- Mark `partially_observable: true` for multilayer boards unless the CAD covers every net.

## 5. Fixture format

```
<fixture>/
  fixture.json                 format pcb-studio-real-board-fixture/1 (docs/schemas/real-board-fixture.schema.json)
  photos/front.jpg, back.jpg, detail-*.jpg
  truth/netlist.net | netlist.json
  truth/components.json
  truth/measurements.csv       (optional; required when source is independent-measurement)
```

Check a fixture: `python scripts/real_board_fixture.py check <fixture>` (missing fields, path safety, hashes, front+back photos, truth not Studio-derived, truth pins exist in the component list).

## 6. Running the benchmark

1. Reconstruct the board in Studio from the fixture photos only (do not open the truth files while working). Record time spent.
2. Score the reconstruction: `python scripts/real_board_fixture.py score <fixture> <project folder> --report score.json`. It reports component coverage, pin-identifier mismatches, verified-pair precision/recall, **false joins**, coverage of connected truth pins, unresolved pins and splits.
3. Detector baseline on reviewed boards: build a dataset in Tools → Training studio, then `python scripts/benchmark_detection.py --dataset <dataset> --split test --report detector-real.json` (precision/recall/F1 at IoU 0.5 and 0.75, recall per class, score calibration, latency, memory).
4. Registration: compare `registration.loo_rms_mm` and the worst residual with the fixture's caliper-measured landmarks.
5. Record commit SHA, OS, tool and model versions, the exact commands, stdout, failures and skips in TEST_RESULTS.txt.

## 7. Acceptance gates (proposed by the assessment; not yet met)

| Gate | Criterion | Status |
|---|---|---|
| Evidence integrity | All invalid-state, forged-history and conflicting-link tests pass; no known false verified joins | Met in tests (v0.12); real-board confirmation pending |
| Detection | ≥ 95 % precision / ≥ 90 % recall per supported class on an independent real-board test set | Not met: baseline is P 0.79 / R 0.83 on **synthetic** boards; no real data |
| OCR | ≥ 95 % exact marking accuracy on defined readable samples; unreadable coverage reported separately | Not measured |
| Registration | RMS < 0.1 mm on suitable calibrated fixtures, plus worst and hold-out residual | Synthetic only |
| Exports | 100 % verified net equivalence, exact pin identity mapping, zero fabricated coordinates, explicit omissions | Met in tests (export audit, kicad-cli round trip); OpenBoardView not run |
| Concurrency | No silent overwrite in repeated synchronized multi-process tests; crash recovery | Met in tests (v0.12) |
| AI / privacy | Mutation consent tests pass; offline mode sends no data; opt-in live provider tests with budget controls | Mutation tests met; live provider tests not run |
| Packaging | Clean install/start/self-test/uninstall per supported OS; checksums; limitations documented | CI runners only |

## 8. Before the first real run

- Owner supplies the first five simple boards with known connectivity, and names a measurement reviewer.
- For each, prepare the fixture and run `check` until it reports no problems.
- Run the procedure in §6 and record the results as **real-board evidence** in TEST_RESULTS.txt, separately from synthetic results.
