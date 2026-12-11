"""Build the installable packages for the current OS.

Linux:   dist/pcb-studio-<ver>-linux-x86_64.tar.gz and dist/pcb-studio_<ver>_amd64.deb
Windows: dist/PCB-Studio-<ver>-windows-x64-setup.exe (Inno Setup, per-user, no admin)
Both:    the frozen app is self-tested (--selftest) before packaging, and dist/SHA256SUMS is written.

Run from the repository root in a clean virtual environment:
    python -m pip install -r requirements-build.txt
    python packaging/build.py
SOURCE_DATE_EPOCH (default: the last git commit time) fixes archive timestamps.
"""
import re, gzip, hashlib, zipfile, os, shutil, subprocess, sys, tarfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pcb_studio import __version__ as VERSION  # noqa: E402

DIST, BUILD = ROOT / 'dist', ROOT / 'build'


def run(cmd, **kw):
    print('+', ' '.join(map(str, cmd)), flush=True)
    subprocess.run(cmd, check=True, cwd=ROOT, **kw)


def epoch():
    if os.environ.get('SOURCE_DATE_EPOCH'):
        return int(os.environ['SOURCE_DATE_EPOCH'])
    try:
        return int(subprocess.run(['git', 'log', '-1', '--format=%ct'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip())
    except Exception:
        return int(time.time())


def version_info():
    nums = (VERSION.split('.') + ['0', '0', '0'])[:3] + ['0']
    tup = ', '.join(str(int(re.match(r'\d*', n).group() or 0)) for n in nums)
    (BUILD / 'version_info.txt').write_text(f'''VSVersionInfo(ffi=FixedFileInfo(filevers=({tup}), prodvers=({tup})), kids=[
  StringFileInfo([StringTable('040904B0', [StringStruct('CompanyName', 'PCB Reverse Engineering Studio contributors'),
    StringStruct('FileDescription', 'PCB Reverse Engineering Studio'), StringStruct('FileVersion', '{VERSION}'),
    StringStruct('ProductName', 'PCB Reverse Engineering Studio'), StringStruct('ProductVersion', '{VERSION}'),
    StringStruct('LegalCopyright', 'MIT License')])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])
''', encoding='utf-8')


def freeze():
    BUILD.mkdir(exist_ok=True)
    run([sys.executable, str(ROOT / 'packaging' / 'make_icon.py'), str(BUILD / 'icon')])
    version_info()
    run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--distpath', str(DIST), '--workpath', str(BUILD / 'pyi'),
         str(ROOT / 'packaging' / 'pcb-studio.spec')])
    app = DIST / 'pcb-studio'
    normalise_zips(app, epoch())
    cli = app / ('pcb-studio-cli.exe' if os.name == 'nt' else 'pcb-studio-cli')
    run([str(cli), '--selftest'])
    return app


def normalise_zips(app, ts):
    """PyInstaller stamps base_library.zip entries with the build time; rewrite them with SOURCE_DATE_EPOCH."""
    stamp = time.gmtime(max(ts, 315532800))[:6]
    for z in app.rglob('base_library.zip'):
        with zipfile.ZipFile(z) as src:
            items = sorted(((i, src.read(i)) for i in src.infolist()), key=lambda x: x[0].filename)
        tmp = z.with_suffix('.tmp')
        with zipfile.ZipFile(tmp, 'w') as dst:
            for i, data in items:
                n = zipfile.ZipInfo(i.filename, stamp); n.compress_type = i.compress_type; n.external_attr = i.external_attr
                dst.writestr(n, data)
        os.replace(tmp, z)


def _tarinfo(t, ts):
    t.mtime = ts; t.uid = t.gid = 0; t.uname = t.gname = 'root'
    return t


def linux(app, ts):
    arch = 'x86_64'
    tgz = DIST / f'pcb-studio-{VERSION}-linux-{arch}.tar.gz'
    with open(tgz, 'wb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=ts) as gz, tarfile.open(fileobj=gz, mode='w') as tf:
        for f in sorted(app.rglob('*')):
            tf.add(f, arcname=f'pcb-studio-{VERSION}/' + f.relative_to(app).as_posix(), recursive=False, filter=lambda t: _tarinfo(t, ts))
    deb = BUILD / 'deb'; shutil.rmtree(deb, ignore_errors=True)
    opt = deb / 'opt' / 'pcb-studio'; shutil.copytree(app, opt)
    (deb / 'usr' / 'bin').mkdir(parents=True)
    os.symlink('/opt/pcb-studio/pcb-studio', deb / 'usr' / 'bin' / 'pcb-studio')
    os.symlink('/opt/pcb-studio/pcb-studio-cli', deb / 'usr' / 'bin' / 'pcb-studio-cli')
    apps = deb / 'usr' / 'share' / 'applications'; apps.mkdir(parents=True)
    (apps / 'pcb-studio.desktop').write_text('[Desktop Entry]\nType=Application\nName=PCB Reverse Engineering Studio\n'
                                             'Comment=Reconstruct PCB connectivity from photos and verified measurements\n'
                                             'Exec=pcb-studio %f\nIcon=pcb-studio\nCategories=Development;Electronics;Engineering;\nTerminal=false\n', encoding='utf-8')
    icons = deb / 'usr' / 'share' / 'icons' / 'hicolor' / '256x256' / 'apps'; icons.mkdir(parents=True)
    shutil.copy(BUILD / 'icon.png', icons / 'pcb-studio.png')
    size = sum(f.stat().st_size for f in deb.rglob('*') if f.is_file() and not f.is_symlink()) // 1024
    (deb / 'DEBIAN').mkdir()
    (deb / 'DEBIAN' / 'control').write_text(
        f'Package: pcb-studio\nVersion: {VERSION}\nSection: electronics\nPriority: optional\nArchitecture: amd64\n'
        f'Installed-Size: {size}\nMaintainer: PCB Reverse Engineering Studio contributors <noreply@github.com>\n'
        'Depends: libc6 (>= 2.35), libx11-6, libxext6, libxft2, libxss1, libfontconfig1, libfreetype6\nRecommends: tesseract-ocr\nSuggests: kicad, ollama\n'
        'Homepage: https://github.com/shubietah/PCB-Reverse-Engineering-Studio\n'
        'Description: Offline PCB reverse-engineering workbench (alpha)\n'
        ' Reconstructs connectivity from PCB photos and technician-verified measurements,\n'
        ' keeping verified, visual, inferred and unknown evidence separate.\n', encoding='utf-8')
    for f in deb.rglob('*'):
        if not f.is_symlink():
            os.utime(f, (ts, ts))
    out = DIST / f'pcb-studio_{VERSION}_amd64.deb'
    run(['dpkg-deb', '--root-owner-group', '--build', str(deb), str(out)], env={**os.environ, 'SOURCE_DATE_EPOCH': str(ts)})
    return [tgz, out]


def windows(app):
    iscc = shutil.which('iscc') or next((str(p) for p in (Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')) / 'Inno Setup 6' / 'ISCC.exe',
                                                          Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Inno Setup 6' / 'ISCC.exe') if p.is_file()), None)
    if not iscc:
        raise SystemExit('Inno Setup 6 (ISCC.exe) not found: https://jrsoftware.org/isdl.php')
    run([iscc, f'/DAppVersion={VERSION}', f'/DSourceDir={app}', f'/DOutputDir={DIST}', f'/DIconFile={BUILD / "icon.ico"}',
         str(ROOT / 'packaging' / 'installer.iss')])
    return [DIST / f'PCB-Studio-{VERSION}-windows-x64-setup.exe']


def main():
    ts = epoch()
    shutil.rmtree(DIST, ignore_errors=True)
    app = freeze()
    outs = windows(app) if os.name == 'nt' else linux(app, ts)
    lines = [f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}' for p in outs]
    (DIST / 'SHA256SUMS').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
