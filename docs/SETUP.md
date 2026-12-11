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

## Troubleshooting
If setup fails, verify Python/Tk, permissions and dependency compatibility. If the Ollama model is missing, check ollama list and the exact tag. If OCR fails, verify tesseract is on PATH. If the computer lacks GPU memory, choose a smaller model or CPU processing. Do not expose the Ollama server to the Internet.

Optional KiCad download: https://www.kicad.org/download/ (native editable schematic integration is planned).
