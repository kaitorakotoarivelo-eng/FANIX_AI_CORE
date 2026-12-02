"""Interface des agents FANIX : schéma de mission, résultat, contexte d'exécution."""
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from .permissions import Permission


@dataclass
class Field:
    """Champ du formulaire d'une mission (l'interface est générée à partir de ces champs)."""
    key: str
    label: str
    kind: str = "text"            # text | multiline | int | bool | choice | path
    default: Any = ""
    choices: tuple = ()
    help: str = ""
    required: bool = False
    min: int = 0
    max: int = 10**9


@dataclass
class Event:
    title: str
    body: str = ""
    level: str = "info"           # info | alerte | erreur
    data: dict = field(default_factory=dict)


@dataclass
class AgentResult:
    summary: str = ""
    events: list[Event] = field(default_factory=list)
    state: Optional[dict] = None          # nouvel état persistant de la mission
    next_run: Optional[float] = None      # remplace la prochaine échéance calculée
    disable: bool = False                 # désactive la mission (ex. rappel unique)


@dataclass
class Context:
    cfg: Any
    db: Any
    journal: Any
    http: Any
    llm: Any
    engine: Any
    data_dir: Path
    stop: threading.Event
    authorize: Callable[..., None]        # authorize(permission, action, details="")


class Agent(ABC):
    id: str = ""
    name: str = ""
    icon: str = "◆"
    description: str = ""
    required_permissions: tuple[Permission, ...] = ()
    fields: list[Field] = []
    schedulable: bool = True
    default_interval_s: int = 3600
    min_interval_s: int = 60
    uses_llm: bool = False                # le LLM est facultatif : l'agent doit fonctionner sans

    def default_params(self) -> dict:
        return {f.key: f.default for f in self.fields}

    def validate(self, params: dict) -> list[str]:
        errors = []
        for f in self.fields:
            v = params.get(f.key)
            if f.required and (v is None or str(v).strip() == ""):
                errors.append(f"« {f.label} » est obligatoire.")
            if f.kind == "int" and v not in (None, ""):
                try:
                    n = int(v)
                    if not f.min <= n <= f.max:
                        errors.append(f"« {f.label} » doit être entre {f.min} et {f.max}.")
                except (TypeError, ValueError):
                    errors.append(f"« {f.label} » doit être un nombre.")
        return errors

    def schedule_for(self, params: dict, interval_s: int) -> tuple[int, Optional[float]]:
        """(intervalle, première échéance) d'une nouvelle mission. Surchargé si l'agent fixe son horaire."""
        return interval_s, (time.time() if interval_s > 0 else None)

    @abstractmethod
    def run(self, mission: dict, ctx: Context) -> AgentResult:
        """Exécute une passe. Doit être courte, tolérante aux pannes, et ne jamais bloquer longtemps."""
