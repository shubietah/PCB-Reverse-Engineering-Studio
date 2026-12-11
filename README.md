# PCB Reverse Engineering Studio

**Free, open-source • Windows & Linux • Offline-first • Alpha v0.1.1**

A desktop workbench for reconstructing electrical connectivity from actual PCB photographs, component identification and technician-verified measurements. No paid AI API or website is required. Local AI is optional, and its findings remain hypotheses until independently verified.

## What works today

- Local projects with front/back PCB image import, zoom/pan, manual component and pin annotation.
- Optional Tesseract OCR of component crops and OpenCV visual-line candidate preview.
- Evidence-based connections (inferred, visual, electrical, rejected), measurement log and conflict detection.
- Verified netlist JSON, generic net-labelled SVG, CSV tables, KiCad-style XML netlist exchange and project snapshot.
- Optional local Ollama vision-model assistant, manual external agent task export and notes import.
- Built-in Help → Setup & Downloads with installation instructions, model configuration, official links and installed-tool checks.

**Limitations:** Alpha software. No automatic component detection, copper segmentation, multilayer reconstruction, boardview generation, native editable KiCad schematic, direct cloud AI API, trained PCB-specific model or binary installer yet. The generic SVG and XML netlist are not a validated KiCad schematic. Hidden copper cannot be recovered reliably from exterior photos. Do not use output for manufacture or safety-critical decisions without independent verification.

## Download and install

Download the [source ZIP](https://github.com/shubietah/PCB-Reverse-Engineering-Studio/archive/refs/heads/main.zip) or clone:

    git clone https://github.com/shubietah/PCB-Reverse-Engineering-Studio.git
    cd PCB-Reverse-Engineering-Studio

### Windows

Install 64-bit [Python 3.11 or 3.12](https://www.python.org/downloads/windows/) with Tcl/Tk and the Python launcher. Extract the source to a permanent directory. From PowerShell in the project root, review and run:

    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1

The process-only execution-policy flag applies to this invocation. The script creates a virtual environment, installs dependencies and starts Studio. No administrator rights are required for the application. Later double-click scripts\start-windows.bat.

### Linux (Debian/Ubuntu)

    sudo apt install python3 python3-venv python3-tk tesseract-ocr
    bash scripts/setup-linux.sh

Later run:

    bash scripts/start-linux.sh

Initial installation requires Internet access. OpenCV may need system libraries on some distributions. For core-only use, create a Python virtual environment and install requirements.txt instead of requirements-vision.txt, then execute run.py using that environment's Python.

## Offline AI and teaching the model

Install [Ollama](https://ollama.com/download) if desired. Open Help → Setup & Downloads for detailed steps, links and model checks. A candidate vision model is Qwen2.5-VL; use the exact tag listed by your Ollama installation. Example:

    ollama pull qwen2.5vl:7b
    ollama list
    ollama create pcb-engineer -f docs/Modelfile

Select the installed model name in the AI assistant. The 7B model requires several GB of storage and additional memory; smaller models may be appropriate for low-resource PCs. Model availability and licences vary. Download only models whose terms you accept.

The application sends the [engineering protocol](docs/AI_ENGINEERING_PROTOCOL.md) with each request. The custom Modelfile is prompt conditioning, **not fine-tuning**. The [training plan](docs/AI_TRAINING_PLAN.md) describes a local technical retrieval system, labelled board datasets, specialized vision models and optional fine-tuning. Neither trained PCB weights nor proprietary datasheets are included.

The app's AI HTTP request goes to 127.0.0.1:11434 only on explicit user action, without proxy or redirect. Ollama's own configuration determines whether its selected model runs locally; avoid cloud models for confidential projects. Photos are optional and resized for AI requests. External agent handover is manual: export, inspect the files, share only authorized material, then import findings as unverified notes. No automatic external uploads.

## First project

Open examples/demo_board with Open project. This is a synthetic training fixture, not a real PCB or physical measurement. Create a separate folder for each real project. Import both sides, add components and pins, record candidate connections and measurements, then verify direct electrical equivalence before marking links electrical. A continuity beep alone does not prove a direct copper connection. Green overlay lines represent recorded electrical links, not physical trace paths. Export to an empty separate folder. Unresolved links do not merge into verified nets; contradictory rejected links block verified export.

## Development and testing

    python -m unittest discover -s tests -v

See [roadmap](docs/ROADMAP.md), [architecture](docs/ARCHITECTURE.md), [contributing](CONTRIBUTING.md), [security](SECURITY.md) and [changelog](CHANGELOG.md).

Previous v0.1 prototype: six core tests and Linux Xvfb GUI startup were reported passing. Windows runtime, real PCB accuracy, live Ollama inference and KiCad import have not been validated. See TEST_RESULTS.txt; the new source import and setup changes require fresh validation. CI configuration is a proposed cross-platform gate, not evidence of passing CI.

## Privacy and licensing

Keep confidential images, measurements, projects and credentials outside this repository. Only use authorized boards and data. No third-party model weights are redistributed. Source code is MIT-licensed; dependencies, AI models and reference material retain their own terms. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). No warranty or guarantee of electrical accuracy.
