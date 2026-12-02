"""FANIX COMPAGNON : envoie les messages spontanés des personnages (bonjour, nouvelles, dates importantes)."""
import time

from ..companion import CompanionStore, decide_proactive, important_today, proactive_text, select_facts
from .base import Agent, AgentResult, Context, Event


class CompanionAgent(Agent):
    id = "companion"
    name = "FANIX COMPAGNON"
    icon = "💬"
    description = ("Envoie les messages spontanés de tes compagnons virtuels (bonjour le matin, prendre des nouvelles, "
                   "dates importantes). Jamais plus d'un message sans réponse. Réglages dans la page Compagnon.")
    schedulable = False
    uses_llm = True
    fields = []

    def schedule_for(self, params, interval_s):
        return 900, time.time()

    def run(self, mission: dict, ctx: Context) -> AgentResult:
        store, now = CompanionStore(ctx.db), time.time()
        events, sent = [], 0
        for p in store.list_personas():
            if not p["proactive"]:
                continue
            msgs = store.get_messages(p["id"], 60)
            user_ts = max((m["ts"] for m in msgs if m["role"] == "user"), default=None)
            state = store.get_state(p["id"])
            kind = decide_proactive(p, state, user_ts, now)
            if not kind:
                continue
            facts = select_facts(store.list_facts(p["id"]), "", 600)
            text, _ = proactive_text(kind, p, facts, now, ctx.llm, important_today(p, now) or "")
            store.add_message(p["id"], "assistant", text, proactive=True, ts=now)
            day = time.strftime("%Y-%m-%d", time.localtime(now))
            state["proactive_count"] = (state.get("proactive_count", 0) if state.get("proactive_day") == day else 0) + 1
            state.update(proactive_day=day, last_proactive_ts=now)
            if kind == "greeting":
                state["greeted_day"] = day
            elif kind == "date":
                state["date_day"] = day
            store.set_state(p["id"], state)
            events.append(Event(p["name"], text, "alerte", {"persona_id": p["id"]}))
            sent += 1
        return AgentResult(f"{sent} message(s) envoyé(s)" if sent else "Rien à envoyer", events)
