# Building installers and packages (M8)

Studio ships as a self-contained build made with PyInstaller. It includes its own Python, Tk, Pillow, OpenCV (headless), NumPy, pypdf, keyring and the Anthropic SDK. Users do not need Python. Tesseract, KiCad and Ollama stay separate, optional programs; Setup & Downloads detects them.

| Platform | Artifact | Installs to | Admin rights |
|---|---|---|---|
| Windows 10/11 x64 | `PCB-Studio-<version>-windows-x64-setup.exe` (Inno Setup 6) | `%LOCALAPPDATA%\Programs\PCB Studio`, Start menu entry, uninstaller in Apps & features | No (per-user) |
| Debian 12, Ubuntu 22.04/24.04 x64 | `pcb-studio_<version>_amd64.deb` | `/opt/pcb-studio`, `/usr/bin/pcb-studio` and `pcb-studio-cli`, desktop entry and icon | Yes (apt) |
| Other x64 Linux with glibc 2.35+ | `pcb-studio-<version>-linux-x86_64.tar.gz` | Any folder; run `pcb-studio-<version>/pcb-studio` | No |

Every build writes `dist/SHA256SUMS`. Check it before installing: `sha256sum -c SHA256SUMS` (Linux) or `Get-FileHash` (PowerShell).

Model weights, board photos and API keys are never bundled. Projects, the knowledgebase, the model registry and cloud settings live in the user's own folders and survive uninstall.

## Build it yourself

Use the same OS you are building for. PyInstaller does not cross-compile.

    python -m venv .build-venv
    .build-venv/bin/python -m pip install -r requirements-build.txt     # Windows: .build-venv\Scripts\python
    .build-venv/bin/python packaging/build.py

Requirements:
- Python 3.12 with Tk.
- Linux: `dpkg-deb`, for the .deb.
- Windows: Inno Setup 6 (`choco install innosetup`, or https://jrsoftware.org/isdl.php). `ISCC.exe` is found on PATH or in its default folder.

The script does four things:
1. Draws the icon.
2. Freezes the app into `dist/pcb-studio/` with two programs: `pcb-studio` (windowed) and `pcb-studio-cli` (console).
3. Runs `pcb-studio-cli --selftest` on the frozen build and stops if it fails.
4. Packages the build and writes the checksums.

Build Linux packages on the oldest distribution you support. The bundled libpython needs the build machine's glibc or newer, so CI builds on Ubuntu 22.04 (glibc 2.35).

## Checking an installed copy

    pcb-studio-cli --version
    pcb-studio-cli --selftest          # offline core, all exports, KiCad schematic, boardview, analysis, optional libraries, Tk
    pcb-studio --gui-smoke 3           # opens the main window, prints {"gui": "ok", ...}, closes (Linux: needs a display or xvfb-run)

On Windows, use `pcb-studio-cli.exe` for console output. `pcb-studio.exe --gui-smoke 3` reports only through its exit code.

## Release pipeline (.github/workflows/build.yml)

The workflow runs on pull requests that touch the packaging, on `v*` tags and on demand.

| Job | Runner | What it proves |
|---|---|---|
| linux | ubuntu-22.04 | Build, frozen self-test, GUI smoke under Xvfb, a second build that must be byte-identical, artifacts uploaded |
| linux-install-test | fresh `ubuntu:22.04`, `ubuntu:24.04` and `debian:12` containers | Checksum, `apt install ./*.deb` pulls only the declared dependencies, self-test, GUI smoke, `apt remove` leaves no files in `/opt/pcb-studio` |
| windows | windows-latest | Build with Inno Setup, frozen self-test |
| windows-install-test | windows-latest (fresh VM) | Silent per-user install, self-test and GUI smoke from the install folder, silent uninstall removes the folder |
| draft-release | tags only | Creates a draft GitHub release with all artifacts and SHA256SUMS. A maintainer publishes it by hand |

## Reproducibility

- All tool versions are pinned: PyInstaller and its hooks in `requirements-build.txt`, Python 3.12 via `actions/setup-python`, and the runner images named above.
- `SOURCE_DATE_EPOCH` defaults to the last commit time. The build uses it for every timestamp it controls:
  - tar.gz and .deb entries: mtime set to it, uid/gid 0, sorted order;
  - the gzip header;
  - PyInstaller's `base_library.zip`: entries re-stamped and sorted.
- Result: on Linux, two builds of the same commit on the same runner image produce byte-identical .deb and .tar.gz files. This was checked locally (TEST_RESULTS.txt) and CI checks it on every run.
- Builds on a different image, or with newer Python wheels, will differ. Python dependencies not pinned in `requirements-build.txt` float within their declared ranges; use a constraints file if you need identical wheels.
- The Windows installer has not been checked for byte-identical output. Inno Setup and the PE version resources embed build times.

## Hardware and OS matrix

| Configuration | Status |
|---|---|
| x64 Windows Server (GitHub windows-latest runner), install/run/uninstall | Tested in CI |
| x64 Ubuntu 22.04, Ubuntu 24.04, Debian 12 (clean containers, Xvfb) | Tested in CI |
| x64 Ubuntu 24.04 (development container), .deb install, self-test, GUI smoke | Tested manually |
| Windows 10/11 desktop, HiDPI displays | Expected to work (same binaries); not yet tested on physical hardware |
| ARM64 (Windows on ARM, Raspberry Pi, Apple Silicon) | Not built. Run from source |
| macOS | Not supported by the installers. Run from source (unsupported) |
| GPU | Not used by Studio itself. Local AI runs in Ollama, which has its own hardware requirements |

The Linux build is about 280 MB unpacked (about 125 MB compressed). Memory use has not been profiled yet.

## Known limitations

- The installers are not code-signed. Windows SmartScreen will warn on first run, and the .deb is not in an apt repository. Verify the checksums.
- There is no automatic update. Install the new version over the old one. Projects are migrated on load, as before.
- The tar.gz does not check system libraries. Tk needs libX11, libXext, libXft, libXss, fontconfig and freetype; the .deb declares these.
