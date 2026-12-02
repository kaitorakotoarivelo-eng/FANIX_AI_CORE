"""FANIX RAPPEL : rappels uniques ou récurrents (aucun cerveau nécessaire, 100 % fiable)."""
import re
import time
from typing import Optional

from .base import Agent, AgentResult, Context, Event, Field

REPEATS = ("une seule fois", "chaque jour", "chaque semaine")
FORMATS = ("%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M")


def parse_when(text: str, now: Optional[float] = None) -> Optional[float]:
    """'18:30', '2026-12-25 09:00', '25/12/2026 09:00', 'dans 30 minutes' -> timestamp (ou None)."""
    now = now or time.time()
    t = text.strip().lower()
    if m := re.fullmatch(r"dans (\d+) ?(min|minutes?|h|heures?)", t):
        n = int(m.group(1))
        return now + n * (60 if m.group(2).startswith("min") else 3600)
    if m := re.fullmatch(r"(\d{1,2})[:h](\d{2})", t):
        h, mi = int(m.group(1)), int(m.group(2))
        if h > 23 or mi > 59:
            return None
        lt = time.localtime(now)
        ts = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, h, mi, 0, 0, 0, -1))
        return ts if ts > now else ts + 86400
    for f in FORMATS:
        try:
            return time.mktime(time.strptime(t, f))
        except ValueError:
            continue
    return None


class ReminderAgent(Agent):
    id = "reminder"
    name = "FANIX RAPPEL"
    icon = "⏰"
    description = "Rappels à l'heure choisie, une fois ou chaque jour/semaine. Fonctionne sans le cerveau."
    schedulable = False
    fields = [
        Field("message", "Message du rappel", "text", "", required=True),
        Field("when", "Quand ? (18:30 · 2026-12-25 09:00 · dans 30 minutes)", "text", "", required=True),
        Field("repeat", "Répétition", "choice", REPEATS[0], choices=REPEATS),
    ]

    def validate(self, params):
        errors = super().validate(params)
        if str(params.get("when", "")).strip() and parse_when(str(params["when"])) is None:
            errors.append("Heure non comprise. Exemples : 18:30 · 2026-12-25 09:00 · dans 30 minutes")
        return errors

    def schedule_for(self, params, interval_s):
        rep = params.get("repeat")
        interval = 86400 if rep == REPEATS[1] else 604800 if rep == REPEATS[2] else 0
        return interval, parse_when(str(params["when"]))

    def run(self, mission: dict, ctx: Context) -> AgentResult:
        msg = str(mission["params"]["message"])
        ev = Event(f"🔔 {msg}", "Rappel programmé", "alerte")
        interval = mission["interval_s"]
        if interval <= 0:
            return AgentResult("Rappel envoyé", [ev], disable=True)
        nxt, now = (mission["next_run"] or time.time()) + interval, time.time()
        while nxt <= now:
            nxt += interval
        return AgentResult("Rappel envoyé", [ev], next_run=nxt)
