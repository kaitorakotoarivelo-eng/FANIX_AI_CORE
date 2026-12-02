"""Commandes du chat (/web, /reseau, /systeme, /briefing, /rappel, /agents, /aide) : fiables, sans passer par l'IA."""
import time

from .agents import Context
from .agents.brief import build_briefing
from .agents.network import fmt_duration
from .agents.reminder import parse_when
from .agents.research import research
from .missions import create_mission, describe_interval

HELP = """Commandes disponibles :
• /web <question> — recherche sur internet et synthèse avec sources
• /reseau — état de la connexion Internet maintenant
• /systeme — espace disque et mémoire du PC
• /briefing — bilan des dernières 24 h
• /rappel <quand> | <message> — ex. /rappel dans 30 minutes | sortir le pain
• /agents — état des agents et des missions
• /aide — cette liste"""


def is_command(text: str) -> bool:
    return text.startswith("/") and text.split()[0].lower() in {
        "/web", "/reseau", "/réseau", "/systeme", "/système", "/briefing", "/rappel", "/agents", "/aide"}


def handle(text: str, svc) -> str:
    """Exécute une commande (peut prendre quelques secondes : à appeler hors du thread de l'interface)."""
    cmd, _, arg = text.strip().partition(" ")
    cmd, arg = cmd.lower(), arg.strip()
    if cmd == "/aide":
        return HELP
    if cmd == "/web":
        if not arg:
            return "Utilisation : /web <question>"
        agent = svc.agents.get("research")
        text_out, _, _ = research(arg, svc.make_ctx(agent), 3)
        return text_out
    if cmd in ("/reseau", "/réseau"):
        return _network(svc)
    if cmd in ("/systeme", "/système"):
        a = svc.agents.get("system")
        from . import hardware
        import os
        free = a.free_gb("C:\\" if os.name == "nt" else "/")
        ram = hardware.ram_available_mb()
        return f"Disque : {free:.1f} Go libres · RAM disponible : {ram} Mo · cerveau : {svc.engine.state}"
    if cmd == "/briefing":
        return build_briefing(svc.db)[0]
    if cmd == "/rappel":
        when, sep, msg = arg.partition("|")
        if not sep or not msg.strip():
            return "Utilisation : /rappel <quand> | <message>   (ex. /rappel 18:30 | appeler Paul)"
        agent = svc.agents.get("reminder")
        params = {"message": msg.strip(), "when": when.strip(), "repeat": "une seule fois"}
        mid, errors = create_mission(svc.db, agent, f"Rappel : {msg.strip()[:40]}", params)
        if errors:
            return "Rappel non créé : " + " ".join(errors)
        ts = parse_when(when)
        return f"Rappel enregistré pour le {time.strftime('%d/%m/%Y à %H:%M', time.localtime(ts))}."
    if cmd == "/agents":
        return _agents(svc)
    return HELP


def _network(svc) -> str:
    agent = svc.agents.get("network")
    targets = [("1.1.1.1", 53), ("8.8.8.8", 53), ("9.9.9.9", 53)]
    res = agent.probe(targets)
    oks = [r for r in res if r is not None]
    if not oks:
        return "Internet : AUCUNE cible ne répond (connexion coupée ou très instable)."
    dns = agent.dns("example.com")
    txt = f"Internet : en ligne · {sorted(oks)[len(oks) // 2]:.0f} ms ({len(oks)}/{len(targets)} cibles) · " \
          f"DNS {'OK' if dns is not None else 'en panne'}"
    for m in svc.db.list_missions():
        if m["agent"] == "network" and m["state"].get("down_since"):
            txt += f"\nCoupure en cours depuis {fmt_duration(time.time() - m['state']['down_since'])}."
    return txt


def _agents(svc) -> str:
    lines = []
    missions = svc.db.list_missions()
    for a in svc.agents.list_agents():
        ms = [m for m in missions if m["agent"] == a.id]
        active = sum(1 for m in ms if m["enabled"])
        miss = svc.agents.missing(a.id)
        status = "autorisation manquante" if miss else (f"{active} mission(s) active(s)" if ms else "aucune mission")
        lines.append(f"• {a.icon} {a.name} — {status}")
    lines.append(f"\nPlanificateur : {'EN PAUSE' if svc.cfg['agents_paused'] else 'actif'}")
    for m in missions[:12]:
        lines.append(f"  – {m['title']} ({describe_interval(m['interval_s'])}) : {m['last_status'] or 'jamais lancée'}")
    return "\n".join(lines)
