"""Journal des opérations (JSON lines). Sert aussi au futur système d'agents."""
import json
import threading
import time
from pathlib import Path

from .paths import data_dir


class Journal:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else data_dir() / "journal.jsonl"
        self._lock = threading.Lock()

    def log(self, event: str, **details) -> None:
        entry = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "event": event, **details}
        try:
            with self._lock, self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def tail(self, n: int = 200) -> list[str]:
        try:
            with self._lock:
                lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        return lines[-n:]
