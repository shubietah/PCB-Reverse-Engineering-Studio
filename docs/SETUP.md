# Setup & Downloads

## Essential application
Easiest: install the Windows installer or the Linux .deb/.tar.gz from the GitHub release page; they include Python, Tk, Pillow, OpenCV, pypdf, keyring and the Anthropic SDK. Verify with `pcb-studio-cli --selftest`. Build details and the tested OS matrix: docs/BUILDING.md.

From source:
Windows: install Python 3.11/3.12 with Tk and launcher from https://www.python.org/downloads/windows/ ; run the reviewed setup script from the source root:
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1
Later use scripts\start-windows.bat.

Linux (Debian/Ubuntu):
sudo apt install python3 python3-venv python3-tk tesseract-ocr
bash scripts/setup-linux.sh
Later: bash scripts/start-linux.sh

Core-only dependency: Pillow. Optional vision: OpenCV and NumPy. Tesseract is a separate executable with English language data. Check tesseract --version. Install instructions: https://tesseract-ocr.github.io/tessdoc/Installation.html

## Optional offline AI
1. Download Ollama from https://ollama.com/download and install it. Restart Studio if PATH changes.
2. In a terminal, choose a locally executable vision model, for example:
   ollama pull qwen2.5vl:7b
   ollama list
   A smaller tag such as qwen2.5vl:3b may suit a low-memory PC. Check the catalog for availability: https://ollama.com/library/qwen2.5vl
3. Start the local Ollama service if it is not already running (ollama serve). The application expects 127.0.0.1:11434.
4. From the application source root, optionally create the specialist prompt configuration:
   ollama create pcb-engineer -f docs/Modelfile
5. In AI assistant press Refresh: Studio lists the installed models (photo-capable ones are named in the status line). You can also use Download model… to have the local Ollama server pull a model. Choose pcb-engineer or another installed tag. Choose Include PCB photos only when required. Ask a specific engineering question. Verify all output independently.
6. To test offline operation, disable Internet access after the dependencies and weights are installed. Use local model tags only; Ollama cloud configuration is outside Studio's control.

The custom configuration and operating protocol teach a workflow by prompting, not model-weight training. For actual training see AI_TRAINING_PLAN.md. No model is bundled. Download sizes and RAM/VRAM needs vary. No API credentials are needed for local processing.

Answers that follow the JSON response contract in AI_ENGINEERING_PROTOCOL.md become **proposals** in the AI assistant tab: candidate connections, candidate part identities and suggested checks. Accept one (with a reviewer note) to record it as a visual/inferred/unknown candidate with source "ai", or reject it. A model that claims a connection is "verified" is downgraded to an inferred candidate; endpoints that do not exist in the project are dropped and listed.

## External agents
Export agent task, inspect AGENT_TASK.md and project-context.json, share only approved material and manually attach relevant photos if authorized. Import agent answer reads the returned text/JSON into the same proposal review list.

## Cloud AI (optional, off by default)
Studio can send a request to Anthropic Claude, OpenAI or Google Gemini, but only when you ask, after a preview, and within a monthly spending cap. The cap is a local estimate kept on this computer (worst case reserved before each request, reconciled with the usage the provider reports); it is not a limit the provider enforces, so also set a spending limit in the provider's own console. Any change to the request after the preview (text, photos, model, destination or options) needs a new preview and confirmation.
1. Install the optional packages: python -m pip install -r requirements-cloud.txt (the Anthropic SDK and keyring).
2. AI assistant → Cloud AI settings & keys: set a monthly cap in USD (0 keeps cloud AI disabled). For Claude the default model is claude-opus-5-5 with list prices filled in; for OpenAI and Gemini enter the model name and its current prices. Optionally let Claude retry a declined request on a fallback model (on by default; counted at 1.25× in the estimate).
3. Keys: "Save key in OS credential store" uses Windows Credential Manager, macOS Keychain or the Linux Secret Service (GNOME Keyring/KWallet). Alternatives: the ANTHROPIC_API_KEY / OPENAI_API_KEY / GEMINI_API_KEY environment variable, a key for this session only, or for Claude a profile from ant auth login. Keys are never written to projects, settings or logs.
4. Ask cloud AI… shows the exact message, the photos that would be sent (only if Include PCB photos is ticked; downscaled JPEG copies), the destination and the worst-case cost. Tick the consent box and press Send. Changing anything requires a new preview.
What is sent: parts, pins, pin names, identifications, connection records and measurements. Not sent: project name, notes, audit trail, file names, hashes or earlier AI answers. The provider's own data-retention terms apply. Spending is recorded (without content) in cloud-ai.json next to the knowledgebase.

## Optional vision and knowledge features
Two-photo stitching (File → Stitch two photos), component detection and trace-candidate preview need OpenCV and NumPy; datasheet PDF indexing needs pypdf. All three are in requirements-vision.txt (installed by the setup scripts). Core annotation, registration, calibration and the knowledgebase need only Pillow and Python's built-in SQLite.

### Marking OCR (Tesseract)
- Linux: sudo apt install tesseract-ocr
- Windows: install a Tesseract build (the Tesseract project links to the UB Mannheim installers: https://github.com/UB-Mannheim/tesseract/wiki). Studio also looks in C:\Program Files\Tesseract-OCR if it is not on PATH.
Photograph markings square-on with raking light; OCR results are candidates to compare with the part.

### Knowledgebase
Stored per user (Windows %APPDATA%\PCBStudio\knowledge.sqlite, Linux ~/.local/share/pcb-studio/knowledge.sqlite). Import packs or datasheet PDFs from the Library tab. Nothing is downloaded or bundled. See docs/KNOWLEDGEBASE.md for the pack format.

## Instruments and CAD
No drivers are needed: export readings from your meter's PC software or data logger as CSV/TSV and use Measurements → Import instrument CSV. For CAD comparison, export a netlist from KiCad (File → Export → Netlist, KiCad format) and use Nets → Compare with CAD netlist. See docs/VERIFICATION.md.

## KiCad (optional)
Install KiCad 7 or newer from https://www.kicad.org/download/ (Windows installer, or `sudo apt install kicad` on Ubuntu 24.04 and later). Exports always include schematic.kicad_sch; open it in KiCad's Schematic Editor. Nets → KiCad round-trip check needs kicad-cli, which Studio finds on PATH or in C:\Program Files\KiCad\<version>\bin. Boardview files (boardview.brd) open in OpenBoardView (https://github.com/OpenBoardView/OpenBoardView/releases).

## Local web UI (optional)
Nothing to install. In the desktop app use Tools → Open in browser (local web UI), or run `pcb-studio-cli --web <folder>` and open the printed link. It listens on this computer only. See docs/WEB.md.

## Verify an installation
From the source root, with the virtual environment's Python:
python -m unittest discover -s tests -v
On a headless Linux machine prefix the command with xvfb-run -a (package xvfb). Help → Setup & Downloads → Downloads & checks shows the Studio version, project schema, Python, Tk, Pillow, OpenCV, Tesseract, Ollama and KiCad CLI status.
Projects created by earlier versions (schema 1–4) open automatically and are upgraded to schema 5 when saved; keep a backup copy if you also use an older version.

## Troubleshooting
If setup fails, verify Python/Tk, permissions and dependency compatibility. If the Ollama model is missing, check ollama list and the exact tag. If OCR fails, verify tesseract is on PATH. If the computer lacks GPU memory, choose a smaller model or CPU processing. Do not expose the Ollama server to the Internet.

