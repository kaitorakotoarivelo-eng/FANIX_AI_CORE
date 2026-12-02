"""Gestionnaire d'agents : enregistrement, permissions, validation humaine, journal."""
from typing import Callable, Optional

from ..audit import Journal
from .base import Agent
from .permissions import SENSITIVE, Permission, PermissionStore

# Idées pour les versions suivantes (non disponibles).
PLANNED_AGENTS = [
    ("Developer Agent", "Aider à écrire et tester du code dans un dossier de projet."),
    ("Files Agent", "Recherche de fichiers et de doublons sur le PC."),
    ("Vision IA", "Décrire les images des caméras (nécessite un modèle capable de voir)."),
]


class PermissionDenied(Exception):
    pass


class AgentManager:
    def __init__(self, journal: Journal, store: Optional[PermissionStore] = None):
        self.journal = journal
        self.store = store or PermissionStore()
        self._agents: dict[str, Agent] = {}
        # (agent_id, action, détails) -> bool ; fournie par l'interface. Sans elle, tout est refusé.
        self.approver: Optional[Callable[[str, str, str], bool]] = None

    def register(self, agent: Agent) -> None:
        if not agent.id:
            raise ValueError("Un agent doit avoir un identifiant.")
        self._agents[agent.id] = agent

    def get(self, agent_id: str) -> Optional[Agent]:
        return self._agents.get(agent_id)

    def list_agents(self) -> list[Agent]:
        return list(self._agents.values())

    def missing(self, agent_id: str) -> list[Permission]:
        a = self._agents.get(agent_id)
        return [p for p in a.required_permissions if not self.store.granted(agent_id, p)] if a else []

    def authorize(self, agent_id: str, permission: Permission, action: str, details: str = "") -> None:
        """Lève PermissionDenied si l'action n'est pas autorisée ; journalise toujours."""
        if agent_id not in self._agents:
            self.journal.log("refus", agent=agent_id, action=action, raison="agent inconnu")
            raise PermissionDenied("Agent inconnu.")
        if not self.store.granted(agent_id, permission):
            self.journal.log("refus", agent=agent_id, action=action, permission=permission.value,
                             raison="permission non accordée")
            raise PermissionDenied(f"Permission « {permission.value} » non accordée.")
        if permission in SENSITIVE:
            ok = bool(self.approver and self.approver(agent_id, action, details))
            if not ok:
                self.journal.log("refus", agent=agent_id, action=action, permission=permission.value,
                                 raison="validation humaine refusée ou indisponible")
                raise PermissionDenied("Action sensible non validée par l'utilisateur.")
        self.journal.log("autorise", agent=agent_id, action=action, permission=permission.value,
                         details=details[:300])
