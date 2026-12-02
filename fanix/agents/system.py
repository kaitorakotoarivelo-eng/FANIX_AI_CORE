"""FANIX SYSTEM : santé du PC (espace disque, mémoire) avec alertes sans répétition."""
import os
import shutil
import time

from .. import hardware
from .base import Agent, AgentResult, Context, Event, Field

COOLDOWN_S = 6 * 3600


class SystemAgent(Agent):
    id = "system"
    name = "FANIX SYSTEM"
    icon = "🩺"
    description = "Surveille la santé du PC : espace disque et mémoire disponibles. Évite les mauvaises surprises."
    default_interval_s = 300
    min_interval_s = 30
    fields = [
        Field("disk_path", "Disque ou dossier à surveiller", "path", "C:\\" if os.name == "nt" else "/"),
        Field("disk_min_gb", "Alerte si moins de (Go) libres", "int", 10, min=1, max=100000),
        Field("ram_min_mb", "Alerte si moins de (Mo) de RAM disponible", "int", 1200, min=100, max=1000000),
    ]

    def free_gb(self, path: str) -> float:
        return shutil.disk_usage(path).free / 1024 ** 3

    def run(self, mission: dict, ctx: Context) -> AgentResult:
        p, st = mission["params"], dict(mission["state"] or {})
        now = time.time()
        last: dict = st.get("alerted", {})
        events: list[Event] = []
        checks = []
        free = self.free_gb(str(p["disk_path"]))
        checks.append(("disk", free < int(p.get("disk_min_gb") or 10),
                       f"Disque presque plein : {free:.1f} Go libres sur {p['disk_path']}."))
        ram = hardware.ram_available_mb()
        if ram:
            checks.append(("ram", ram < int(p.get("ram_min_mb") or 1200),
                           f"Mémoire disponible faible : {ram} Mo."))
        for kind, bad, msg in checks:
            if bad and now - last.get(kind, 0) >= COOLDOWN_S:
                last[kind] = now
                events.append(Event("Alerte système", msg, "alerte"))
            elif not bad and kind in last:
                del last[kind]
                events.append(Event("Système : retour à la normale", kind, "info"))
        st["alerted"] = last
        summary = f"Disque {free:.0f} Go libres" + (f" · RAM libre {ram} Mo" if ram else "") + \
                  f" · cerveau : {getattr(ctx.engine, 'state', '?')}"
        return AgentResult(summary, events, st)
