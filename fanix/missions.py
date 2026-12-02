"""Création et contrôle des missions (utilisé par l'interface et par les commandes du chat)."""
from typing import Optional

from .agents import Agent


def create_mission(db, agent: Agent, title: str, params: dict, interval_s: int = 0) -> tuple[Optional[int], list[str]]:
    """Valide puis crée une mission. Retourne (id, erreurs)."""
    errors = agent.validate(params)
    if not title.strip():
        errors.append("Donne un titre à la mission.")
    if agent.schedulable and 0 < interval_s < agent.min_interval_s:
        errors.append(f"Intervalle trop court : {agent.min_interval_s} s minimum pour cet agent.")
    if errors:
        return None, errors
    interval, next_run = agent.schedule_for(params, interval_s if agent.schedulable else 0)
    return db.add_mission(agent.id, title.strip(), params, interval, next_run), []


def update_mission(db, agent: Agent, mission_id: int, title: str, params: dict, interval_s: int) -> list[str]:
    errors = agent.validate(params)
    if agent.schedulable and 0 < interval_s < agent.min_interval_s:
        errors.append(f"Intervalle trop court : {agent.min_interval_s} s minimum pour cet agent.")
    if errors:
        return errors
    interval, next_run = agent.schedule_for(params, interval_s if agent.schedulable else 0)
    db.update_mission(mission_id, title=title.strip(), params=params, interval_s=interval, next_run=next_run,
                      state={}, errors=0, last_status="")
    return []


def describe_interval(seconds: int) -> str:
    if seconds <= 0:
        return "manuelle"
    if seconds % 86400 == 0:
        return f"tous les {seconds // 86400} j" if seconds > 86400 else "chaque jour"
    if seconds % 3600 == 0:
        return f"toutes les {seconds // 3600} h"
    if seconds % 60 == 0:
        return f"toutes les {seconds // 60} min"
    return f"toutes les {seconds} s"


def sync_companion_mission(db, agent, wanted: bool) -> None:
    """Crée/active (ou désactive) la mission des messages spontanés selon les personnages."""
    existing = [m for m in db.list_missions() if m["agent"] == "companion"]
    if wanted and not existing:
        create_mission(db, agent, "Messages spontanés du compagnon", {}, 0)
    elif existing:
        fields = {"enabled": wanted}
        if wanted and not existing[0]["enabled"]:
            fields["next_run"] = __import__("time").time()
        db.update_mission(existing[0]["id"], **fields)
