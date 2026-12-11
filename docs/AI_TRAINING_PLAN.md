# Teaching the offline AI
## Level 1 — supplied
The operating protocol accompanies each AI request and the Modelfile defines a reusable role. This is prompt conditioning, not fine-tuning. Test actual compliance.
## Level 2 — local retrieval
**Status (v0.4.0):** implemented as pcb_studio/knowledge.py (SQLite + FTS5, cited packs, marking/package filters before fuzzy OCR variants, conflict reporting) and wired into local AI prompts and agent handover. Reviewer workflow and semantic (embedding) similarity are future work.
Build SQLite/FTS of authorized datasheets, markings, pinouts, footprints, verified circuits, repair guides and measurements. Preserve source, licence, revision, package, page, SHA-256 and reviewer. Filter exact MPN/package/revision before semantic similarity. Preserve contradictions and unknowns. Never treat AI predictions as ground truth.
## Level 3 — supervised examples
**Status (v0.9.0):** Tools → Training studio builds datasets (pcb_studio/training.py) from reviewed Studio projects: every board needs a licence (open SPDX id, own-work or authorized-private), a source and a board family; splits are by family and leakage is refused on load; labels are only accepted outlines, confirmed identities, pin anchors, verified nets and rejected pairs (as negatives); each file is hashed in dataset.json; datasets with any private licence are marked "do not publish"; COCO export for external trainers. No real dataset is bundled.
Collect own/open-licence calibrated front/back board photos paired with actual CAD/netlists. Annotate component boxes, pin anchors, pin 1, packages, trace masks, vias, matched sides and exact verified net IDs. Include silkscreen/reflection negatives, isolated neighboring pads, crossings, hidden layers, unmarked passives and low-resistance paths through components. Split by board family, not random crops, to avoid leakage. Pilot 30 simple boards; expand toward 200+ diverse boards if measured coverage warrants.
## Level 4 — local vision models
**Status (v0.4.0):** a classical detection baseline (pcb_studio/detect.py) and a synthetic benchmark (scripts/benchmark_detection.py; tuning seeds 0–19, held-out seeds 1000–1039) define the proposal format and the metric that trained detectors must beat.
Separate component/pad/via detection, OCR, exposed trace segmentation and registration models. Use licensed tools, train with PyTorch if appropriate, export ONNX, benchmark CPU and available accelerators. Pixel segmentation cannot recover concealed copper. Report precision/recall/mAP, IoU, false joins, abstention and speed.
**Status (v0.9.0):** the built-in detector's parameters can be tuned on a dataset's train split and benchmarked on its held-out test split next to the baseline; versions go into a per-user model registry with dataset hash, metrics and licence; activation needs test metrics, a lower-scoring version needs a written override, and rollback is one click. Weight files (e.g. ONNX) can be registered and hash-verified but are not executed yet.
## Level 5 — optional language model fine-tuning
Compare base model + prompts + retrieval with LoRA/QLoRA on held-out board families. Use expert-reviewed instruction/response examples, counterexamples, uncertainties and safe next-test selection. Version datasets and weights, preserve licences, record compute. Do not tune to memorize datasheets or promote AI proposals automatically.
## Proposed acceptance gates
- Exact part top-1/top-3 accuracy and unknown rejection by package.
- Visible trace segmentation IoU, pad-to-pad precision/recall, false joins and unknown coverage.
- Verified netlist precision target >=99%, with recall and abstention disclosed; independent CAD and electrical evidence.
- Assistant grounding, uncertainty, contradicting evidence, prompt injection resistance, no automatic verified edges, no unsafe unsupported advice.
- Single-side, double-side, multilayer partial reconstruction; KiCad round trip, offline Windows/Linux tests and hardware performance.
