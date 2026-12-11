# Setup & Downloads

## Essential application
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
5. In AI assistant enter pcb-engineer or the exact locally installed model tag. Choose Include PCB photos only when required. Ask a specific engineering question. Verify all output independently.
6. To test offline operation, disable Internet access after the dependencies and weights are installed. Use local model tags only; Ollama cloud configuration is outside Studio's control.

The custom configuration and operating protocol teach a workflow by prompting, not model-weight training. For actual training see AI_TRAINING_PLAN.md. No model is bundled. Download sizes and RAM/VRAM needs vary. No API credentials are needed for local processing.

## External agents
Export external agent task, inspect AGENT_TASK.md and project-context.json, share only approved material and manually attach relevant photos if authorized. Import the returned text/JSON as unverified notes. Direct hosted API integration is future work.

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

## Verify an installation
From the source root, with the virtual environment's Python:
python -m unittest discover -s tests -v
On a headless Linux machine prefix the command with xvfb-run -a (package xvfb). Help → Setup & Downloads → Downloads & checks shows the Studio version, project schema, Python, Tk, Pillow, OpenCV, Tesseract, Ollama and KiCad CLI status.
Projects created by earlier versions (schema 1–4) open automatically and are upgraded to schema 5 when saved; keep a backup copy if you also use an older version.

## Troubleshooting
If setup fails, verify Python/Tk, permissions and dependency compatibility. If the Ollama model is missing, check ollama list and the exact tag. If OCR fails, verify tesseract is on PATH. If the computer lacks GPU memory, choose a smaller model or CPU processing. Do not expose the Ollama server to the Internet.

