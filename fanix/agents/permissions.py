"""Système de permissions des agents (V1 : socle, aucune permission accordée par défaut)."""
import json
import threading
from enum import Enum
from pathlib import Path

from ..paths import data_dir


class Permission(str, Enum):
    READ_FILES = "lecture_fichiers"
    WRITE_FILES = "ecriture_fichiers"
    RUN_COMMANDS = "executer_commandes"
    NETWORK = "reseau"
    SCREEN = "capture_ecran"
    CAMERAS = "cameras"
    INPUT_CONTROL = "controle_clavier_souris"


# Ces permissions exigent TOUJOURS une validation humaine avant chaque action.
SENSITIVE = {Permission.WRITE_FILES, Permission.RUN_COMMANDS, Permission.INPUT_CONTROL}


class PermissionStore:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else data_dir() / "permissions.json"
        self._lock = threading.Lock()
        self._grants: dict[str, list[str]] = {}
        try:
            self._grants = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._grants = {}

    def granted(self, agent_id: str, perm: Permission) -> bool:
        return perm.value in self._grants.get(agent_id, [])

    def grant(self, agent_id: str, perm: Permission) -> None:
        with self._lock:
            lst = self._grants.setdefault(agent_id, [])
            if perm.value not in lst:
                lst.append(perm.value)
            self._save()

    def revoke(self, agent_id: str, perm: Permission) -> None:
        with self._lock:
            lst = self._grants.get(agent_id, [])
            if perm.value in lst:
                lst.remove(perm.value)
            self._save()

    def _save(self) -> None:
        self.path.write_text(json.dumps(self._grants, indent=2), encoding="utf-8")
