# PyInstaller spec: one-folder build of PCB Reverse Engineering Studio for Windows and Linux.
# Build with: python -m PyInstaller --noconfirm packaging/pcb-studio.spec   (from the repository root)
import os, sys
from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.getcwd())
icon = os.path.join(ROOT, 'build', 'icon.ico') if sys.platform == 'win32' else None
datas = [(os.path.join(ROOT, 'docs'), 'docs'),
         (os.path.join(ROOT, 'pcb_studio', 'webui'), os.path.join('pcb_studio', 'webui')),
         (os.path.join(ROOT, 'examples'), 'examples'),
         (os.path.join(ROOT, 'README.md'), '.'), (os.path.join(ROOT, 'LICENSE'), '.'),
         (os.path.join(ROOT, 'THIRD_PARTY_NOTICES.md'), '.'), (os.path.join(ROOT, 'CHANGELOG.md'), '.')]
hidden = ['PIL._tkinter_finder'] + collect_submodules('keyring.backends')
for optional in ('cv2', 'numpy', 'pypdf', 'anthropic'):
    try:
        __import__(optional); hidden.append(optional)
    except ImportError:
        pass

a = Analysis([os.path.join(ROOT, 'run.py')], pathex=[ROOT], datas=datas, hiddenimports=hidden,
             excludes=['pytest', 'IPython', 'matplotlib'], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='pcb-studio', console=False, icon=icon,
          version=os.path.join(ROOT, 'build', 'version_info.txt') if sys.platform == 'win32' else None)
# Windows GUI builds have no console; a second console executable runs --selftest/--version in scripts and CI.
exe_cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name='pcb-studio-cli', console=True, icon=icon)
coll = COLLECT(exe, exe_cli, a.binaries, a.datas, strip=False, upx=False, name='pcb-studio')
