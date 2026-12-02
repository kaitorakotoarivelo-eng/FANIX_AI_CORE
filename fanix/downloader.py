"""Téléchargement d'un fichier avec progression (utilisé pour récupérer KoboldCpp)."""
import http.client
import os
import urllib.request
from pathlib import Path
from typing import Callable, Optional

KOBOLDCPP_URL = "https://github.com/LostRuins/koboldcpp/releases/latest/download/koboldcpp_nocuda.exe"
KOBOLDCPP_PAGE = "https://github.com/LostRuins/koboldcpp/releases/latest"


class DownloadError(Exception):
    pass


def download(url: str, dest: Path, progress: Optional[Callable[[int, int], None]] = None,
             cancelled: Optional[Callable[[], bool]] = None, min_size: int = 20 * 1024 * 1024,
             must_start_with: bytes = b"MZ") -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "FANIX-AI-CORE"})
        with urllib.request.urlopen(req, timeout=30) as r, open(part, "wb") as out:
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            while True:
                if cancelled and cancelled():
                    raise DownloadError("Téléchargement annulé.")
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        size = part.stat().st_size
        if total and size != total:
            raise DownloadError("Téléchargement incomplet : relance-le.")
        if size < min_size:
            raise DownloadError("Le fichier téléchargé est trop petit : téléchargement incomplet.")
        with open(part, "rb") as f:
            if must_start_with and not f.read(len(must_start_with)) == must_start_with:
                raise DownloadError("Le fichier téléchargé n'est pas un programme Windows valide.")
        os.replace(part, dest)
        return dest
    except DownloadError:
        part.unlink(missing_ok=True)
        raise
    except (OSError, http.client.HTTPException) as e:
        part.unlink(missing_ok=True)
        raise DownloadError(f"Téléchargement impossible : {e}. Vérifie ta connexion internet.") from e
