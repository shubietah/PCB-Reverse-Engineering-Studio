"""Locate bundled documentation and examples in a source checkout and in an installed (frozen) build."""
import sys
from pathlib import Path


def root():
    """Source tree root, or the PyInstaller bundle folder for installed builds."""
    frozen = getattr(sys, '_MEIPASS', None)
    return Path(frozen) if frozen else Path(__file__).resolve().parent.parent


def doc(name):
    return root() / 'docs' / name


def read_doc(name):
    return doc(name).read_text(encoding='utf-8')
