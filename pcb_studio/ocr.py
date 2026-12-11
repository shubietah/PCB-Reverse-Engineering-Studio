"""Offline OCR of component markings with Tesseract (optional external executable).

Markings are tiny, low-contrast and often rotated, so several preprocessed
variants are tried and every distinct reading is returned with Tesseract's
confidence. Results are candidates for the technician to check against the
part, never an identification.
"""
import csv, io, os, re, shutil, subprocess, tempfile
from pathlib import Path
from PIL import Image, ImageOps, ImageFilter

WINDOWS_DEFAULTS = [r'C:\Program Files\Tesseract-OCR\tesseract.exe', r'C:\Program Files (x86)\Tesseract-OCR\tesseract.exe']
# Tesseract's LSTM engine reports confidence 0 when a character whitelist is set,
# so the default is no whitelist; callers may still pass one.
WHITELIST = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-./+'


def find_tesseract():
    exe = shutil.which('tesseract')
    if exe:
        return exe
    if os.name == 'nt':
        for p in WINDOWS_DEFAULTS + [str(Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs' / 'Tesseract-OCR' / 'tesseract.exe')]:
            if Path(p).is_file():
                return p
    return None


def variants(img, rotations=(0, 90, 180, 270)):
    """Yield (label, image) preprocessing variants of a marking crop."""
    g = ImageOps.grayscale(img)
    if min(g.size) < 120:  # Tesseract prefers glyphs ~30 px high
        f = 120 / max(1, min(g.size)); g = g.resize((max(1, int(g.width * f)), max(1, int(g.height * f))), Image.Resampling.LANCZOS)
    base = ImageOps.autocontrast(g, cutoff=1)
    sharp = base.filter(ImageFilter.UnsharpMask(radius=2, percent=150))
    for rot in rotations:
        for name, im in (('contrast', base), ('sharpened', sharp), ('inverted', ImageOps.invert(base))):
            yield f'{name}, rotated {rot}°', (im.rotate(rot, expand=True, fillcolor=255 if name != 'inverted' else 0) if rot else im)


def _run(exe, im, psm, whitelist):
    with tempfile.TemporaryDirectory() as td:
        fn = Path(td) / 'crop.png'; im.save(fn)
        args = [exe, str(fn), 'stdout', '--psm', str(psm)]
        if whitelist:
            args += ['-c', f'tessedit_char_whitelist={whitelist}']
        out = subprocess.run(args + ['tsv'], capture_output=True, text=True, timeout=30, check=True).stdout
    words = []
    for row in csv.DictReader(io.StringIO(out), delimiter='\t', quoting=csv.QUOTE_NONE):
        t = (row.get('text') or '').strip()
        try:
            conf = float(row.get('conf', -1))
        except ValueError:
            conf = -1
        if t and conf >= 0:
            words.append((int(row.get('line_num') or 0), t, conf))
    if not words:
        return '', 0.0
    lines = {}
    for ln, t, _ in words:
        lines.setdefault(ln, []).append(t)
    text = ' / '.join(' '.join(v) for _, v in sorted(lines.items()))
    return text, sum(c for *_, c in words) / len(words)


def read_marking(img, exe=None, psm=6, whitelist=None, rotations=(0, 90, 180, 270), min_conf=30.0):
    """Return candidate readings [{text, confidence, variant}] sorted by confidence (best first)."""
    exe = exe or find_tesseract()
    if not exe:
        raise RuntimeError('Tesseract not found. Install it (Help → Setup & Downloads) and restart Studio.')
    best = {}
    for label, im in variants(img, rotations):
        text, conf = _run(exe, im, psm, whitelist)
        key = re.sub(r'\s+', ' ', text).strip()
        if key and conf >= min_conf and (key not in best or conf > best[key]['confidence']):
            best[key] = {'text': key, 'confidence': round(conf, 1), 'variant': label}
    return sorted(best.values(), key=lambda r: -r['confidence'])
