"""FANIX BRIEF : briefing quotidien des événements des agents (faits calculés, résumé IA facultatif)."""
import time
from typing import Optional

from ..llmgate import LlmUnavailable
from .base import Agent, AgentResult, Context, Event, Field
from .reminder import parse_when


def build_briefing(db, now: Optional[float] = None, hours: int = 24) -> tuple[str, dict]:
    now = now or time.time()
    events = [e for e in db.list_events(limit=2000, since=now - hours * 3600) if e["agent"] != "brief"]
    alerts = [e for e in events if e["level"] == "alerte"]
    errors = [e for e in events if e["level"] == "erreur"]
    outages = [e for e in events if e["agent"] == "network" and e["title"] == "Internet coupé"]
    lines = [f"Bilan des {hours} dernières heures :"]
    lines.append(f"• {len(alerts)} alerte(s), {len(errors)} erreur(s), {len(events)} événement(s) au total.")
    if outages:
        lines.append(f"• Réseau : {len(outages)} coupure(s) d'Internet.")
    for e in alerts[:8]:
        lines.append(f"  – [{e['agent']}] {e['title']}")
    bad = [m for m in db.list_missions() if m["last_status"] in ("erreur", "permission")]
    if bad:
        lines.append("• Missions à vérifier : " + ", ".join(m["title"] for m in bad[:5]))
    active = sum(1 for m in db.list_missions() if m["enabled"])
    lines.append(f"• {active} mission(s) active(s).")
    return "\n".join(lines), {"alerts": len(alerts), "errors": len(errors), "outages": len(outages)}


class BriefAgent(Agent):
    id = "brief"
    name = "FANIX BRIEF"
    icon = "☀️"
    description = "Un briefing chaque jour à l'heure choisie : tout ce que les agents ont vu, en quelques lignes."
    schedulable = False
    uses_llm = True
    fields = [
        Field("hour", "Heure du briefing (HH:MM)", "text", "08:00", required=True),
        Field("summarize", "Ajouter un résumé du cerveau (si connecté)", "bool", True),
    ]

    def validate(self, params):
        errors = super().validate(params)
        if str(params.get("hour", "")).strip() and parse_when(str(params["hour"])) is None:
            errors.append("Heure invalide (exemple : 08:00).")
        return errors

    def schedule_for(self, params, interval_s):
        return 86400, parse_when(str(params.get("hour") or "08:00"))

    def run(self, mission: dict, ctx: Context) -> AgentResult:
        text, counts = build_briefing(ctx.db)
        if mission["params"].get("summarize", True) and ctx.llm.available():
            try:
                s = ctx.llm.ask("Tu rédis un court briefing matinal en français (4 phrases maximum) à partir de ces "
                                "faits. N'ajoute aucune information.", text, max_tokens=200, timeout=30)
                if s:
                    text += f"\n\nRésumé IA : {s}"
            except LlmUnavailable:
                pass
        res = AgentResult("Briefing envoyé", [Event("Briefing du jour", text, "alerte", counts)])
        now, nxt = time.time(), (mission["next_run"] or time.time()) + 86400
        while nxt <= now:
            nxt += 86400
        res.next_run = nxt
        return res
