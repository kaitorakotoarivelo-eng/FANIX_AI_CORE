"""Emplacements des fichiers. Mode portable : tout reste dans le dossier de FANIX."""
import os
import sys
from pathlib import Path


def app_dir() -> Path:
    if getattr(sys, "frozen", False):  # exécutable PyInstaller
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    d = Path(os.environ.get("FANIX_DATA_DIR") or (app_dir() / "data"))
    d.mkdir(parents=True, exist_ok=True)
    return d
