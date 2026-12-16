"""User-controlled setup guidance. No automatic downloads or network requests."""
import tkinter as tk
from tkinter import ttk, messagebox
from tkinter.scrolledtext import ScrolledText
from pathlib import Path
import platform, sys, shutil, importlib, importlib.util, webbrowser, subprocess, threading, queue
from .resources import root as _root
ROOT = _root()
LINKS = {
    "Python downloads": "https://www.python.org/downloads/",
    "Ollama downloads": "https://ollama.com/download",
    "Vision model catalog": "https://ollama.com/library/qwen2.5vl",
    "Tesseract installation": "https://tesseract-ocr.github.io/tessdoc/Installation.html",
    "Tesseract for Windows (UB Mannheim builds)": "https://github.com/UB-Mannheim/tesseract/wiki",
    "KiCad downloads": "https://www.kicad.org/download/",
    "OpenBoardView (boardview viewer)": "https://github.com/OpenBoardView/OpenBoardView/releases",
    "Anthropic API keys (optional cloud AI)": "https://platform.claude.com/settings/keys",
    "Studio installers (GitHub releases)": "https://github.com/shubietah/PCB-Reverse-Engineering-Studio/releases",
    "GitHub repository": "https://github.com/shubietah/PCB-Reverse-Engineering-Studio",
}
def _version(module):
    try:
        return getattr(importlib.import_module(module),'__version__','installed')
    except Exception:
        return 'not installed'
def _kicad():
    from .kicad_sch import kicad_cli
    exe = kicad_cli()
    if not exe:
        return 'not found (optional: KiCad round-trip check; schematic export works without it)'
    try:
        v = subprocess.run([exe, 'version'], capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception:
        v = 'version unknown'
    return f'{exe} ({v})'


def _tesseract():
    from .ocr import find_tesseract
    return find_tesseract() or 'not found (optional: marking OCR)'


def _kb_status():
    from . import knowledge
    path = knowledge.default_path()
    if not path.exists():
        return f'{path} (not created yet; import a pack from the Library tab)'
    try:
        with knowledge.KnowledgeBase(path) as kb:
            st = kb.stats(); return f"{path} — {st['parts']} parts, {st['markings']} markings, {st['sources']} sources, {st['documents']} pages"
    except Exception as e:
        return f'{path} (unreadable: {e})'


def _ollama():
    from . import ai
    st = ai.local_status(timeout=1)
    if not st['running']:
        return 'not reachable at 127.0.0.1:11434 (optional)'
    return f"{st['version']} — {len(st['models'])} models: " + (', '.join(m['name'] for m in st['models']) or 'none (use AI assistant → Download model)')


def _cloud():
    from . import cloud
    try:
        s = cloud.load_settings()
    except Exception as e:
        return f'settings unreadable: {e}'
    sdk = 'Anthropic SDK installed' if cloud._have_sdk() else 'Anthropic SDK not installed (pip install -r requirements-cloud.txt)'
    store = 'OS credential store available' if cloud.keyring_backend() else 'no OS credential store (keyring not installed or no backend)'
    try:
        spent = f"spent or reserved ${cloud.spent_this_month(s):.4f}"
    except ValueError as e:
        spent = f'LEDGER CORRUPTED, sending blocked ({e})'
    cap = (f"monthly cap ${s['monthly_cap_usd']:.2f} (local estimate, not a provider limit), {spent}"
           if s['monthly_cap_usd'] > 0 else 'disabled (no monthly cap set)')
    return f'{cap}; {sdk}; {store}'


def install_kind():
    if getattr(sys, 'frozen', False):
        return f"installed build ({Path(sys.executable).parent}); self-test: pcb-studio-cli --selftest"
    return f"source checkout ({ROOT})"
def environment_report():
    from . import __version__, core
    return "\n".join([
        f"PCB Studio: {__version__} (project schema {core.SCHEMA_VERSION})",
        f"Installation: {install_kind()}",
        f"OS: {platform.platform()}",
        f"Python: {sys.version.split()[0]}",
        f"Python executable: {sys.executable}",
        f"Tk: {tk.TkVersion}",
        f"Pillow: {_version('PIL')}",
        f"Ollama executable: {shutil.which('ollama') or 'not found on PATH'}",
        f"Tesseract executable: {_tesseract()}",
        f"OpenCV: {'installed' if importlib.util.find_spec('cv2') else 'not installed (optional: stitching, detection)'}",
        f"pypdf: {'installed' if importlib.util.find_spec('pypdf') else 'not installed (optional: datasheet PDF indexing)'}",
        f"Knowledgebase: {_kb_status()}",
        f"KiCad CLI: {_kicad()}",
        f"Local AI (Ollama server): {_ollama()}",
        f"Cloud AI (optional): {_cloud()}",
    ])
def show_setup(parent):
    w=tk.Toplevel(parent); w.title("Setup & Downloads"); w.geometry("850x690"); w.minsize(600,450)
    frame=ttk.Frame(w,padding=12); frame.pack(fill='both',expand=True)
    ttk.Label(frame,text="Setup & Downloads",font=("TkDefaultFont",16,"bold")).pack(anchor='w')
    ttk.Label(frame,text="Local processing works without an AI account. Downloads are optional and user initiated.").pack(anchor='w',pady=(0,10))
    nb=ttk.Notebook(frame); nb.pack(fill='both',expand=True)
    for title,path in [("Installation","README.md"),("Setup, OCR & local AI","docs/SETUP.md"),("Knowledgebase","docs/KNOWLEDGEBASE.md"),("Engineering protocol","docs/AI_ENGINEERING_PROTOCOL.md"),("Training roadmap","docs/AI_TRAINING_PLAN.md")]:
        tab=ttk.Frame(nb,padding=6);nb.add(tab,text=title)
        box=ScrolledText(tab,wrap='word',font=("TkFixedFont",10));box.pack(fill='both',expand=True)
        try:content=(ROOT/path).read_text(encoding='utf-8')
        except OSError as e:content=str(e)
        box.insert('1.0',content);box.configure(state='disabled')
        def copy(text=content):
            w.clipboard_clear();w.clipboard_append(text)
        ttk.Button(tab,text="Copy instructions",command=copy).pack(anchor='e',pady=4)
    tab=ttk.Frame(nb,padding=8);nb.add(tab,text="Downloads & checks")
    ttk.Label(tab,text="Official download pages (open in browser)").pack(anchor='w')
    for title,url in LINKS.items():
        ttk.Button(tab,text=title,command=lambda u=url:webbrowser.open(u)).pack(fill='x',pady=2)
    output=ScrolledText(tab,height=9,wrap='word');output.pack(fill='both',expand=True,pady=5);output.insert('1.0',environment_report())
    def refresh():
        output.delete('1.0','end');output.insert('1.0',environment_report())
    ttk.Button(tab,text="Refresh installed tools",command=refresh).pack(anchor='w')
    results=queue.Queue()
    def list_models():
        exe=shutil.which('ollama')
        if not exe:
            messagebox.showinfo("Ollama","Install Ollama first and restart Studio if PATH changed.",parent=w);return
        button.configure(state='disabled')
        def worker():
            try:
                r=subprocess.run([exe,'list'],capture_output=True,text=True,timeout=20,check=True)
                results.put(r.stdout)
            except Exception as e:results.put(str(e))
        threading.Thread(target=worker,daemon=True).start()
        def poll():
            try:s=results.get_nowait()
            except queue.Empty:
                w.after(200,poll);return
            output.insert('end',"\n\nOllama models:\n"+s);button.configure(state='normal')
        w.after(200,poll)
    button=ttk.Button(tab,text="List installed Ollama models",command=list_models);button.pack(anchor='w')
    ttk.Button(frame,text="Close",command=w.destroy).pack(anchor='e',pady=(8,0))
