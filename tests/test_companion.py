import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from fanix import companion as C                       # noqa: E402
from fanix.db import Database                          # noqa: E402
from fanix.llmgate import LlmUnavailable               # noqa: E402
from fanix.missions import sync_companion_mission      # noqa: E402
from test_agents import Env, FakeLlm                   # noqa: E402


class SmartLlm:
    """Faux cerveau de test : répond selon la consigne reçue."""
    def __init__(self, ok=True):
        self.ok, self.calls = ok, []

    def available(self):
        return self.ok

    def ask(self, system, user, max_tokens=300, timeout=90):
        if not self.ok:
            raise LlmUnavailable("hors ligne")
        self.calls.append(system[:30])
        if "tableau JSON" in system:
            return 'Voici :\n```json\n["Il s\'appelle Marc", "Il aime le football", "ok"]\n```'
        if "résumé" in system:
            return "Marc a parlé de football et de son travail."
        return "Bonjour mon cœur, belle journée !"


def make_store(t):
    return C.CompanionStore(Database(Path(t) / "x.db"))


def at(hour, minute=0, day_offset=0):
    t = time.localtime()
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday + day_offset, hour, minute, 0, 0, 0, -1))


class TestStore(unittest.TestCase):
    def test_personas_messages_facts(self):
        with tempfile.TemporaryDirectory() as t:
            s = make_store(t)
            pid = s.create_persona({"name": "Léa", "user_name": "Marc"})
            self.assertEqual(s.get_persona(pid)["relation"], "compagne")      # valeurs par défaut
            s.update_persona(pid, {"name": "Léa", "emojis": "aucun"})
            self.assertEqual(s.list_personas()[0]["emojis"], "aucun")
            for i in range(5):
                s.add_message(pid, "user" if i % 2 == 0 else "assistant", f"m{i}")
            self.assertEqual([m["content"] for m in s.get_messages(pid, 2)], ["m3", "m4"])
            self.assertTrue(s.add_fact(pid, "Il s'appelle Marc"))
            self.assertFalse(s.add_fact(pid, "il s'appelle marc."))              # doublon
            self.assertFalse(s.add_fact(pid, "Il s'appelle Marc et vit à Tana"))  # contient l'existant
            self.assertTrue(s.add_fact(pid, "Il aime le football"))
            self.assertEqual(len(s.list_facts(pid)), 2)
            s.clear_messages(pid)
            self.assertEqual(s.get_messages(pid), [])
            s.delete_persona(pid)                                                # cascade
            self.assertEqual(s.list_facts(pid), [])


class TestPrompt(unittest.TestCase):
    def test_system_and_history(self):
        p = C.persona_data({"name": "Léa", "user_name": "Marc", "background": "Elle aime la mer."})
        sys_prompt = C.build_system(p, ["Il aime le football"], "On a parlé de foot.", at(10), absent_hours=30)
        for s in ("Tu es Léa", "Marc", "Il aime le football", "On a parlé de foot.", "depuis environ 30 heures",
                  "Elle aime la mer.", "sincèrement si tu es humaine", "Pas de contenu sexuel explicite"):
            self.assertIn(s, sys_prompt)
        msgs = [{"id": i, "role": "user", "content": "x" * 300} for i in range(100)]
        kept, dropped = C.split_history(msgs, sys_prompt, 4096, 200)
        self.assertEqual(len(kept) + len(dropped), 100)
        self.assertEqual(kept[-1]["id"], 99)
        self.assertGreater(len(dropped), 50)

    def test_select_facts_prefers_relevant(self):
        facts = [{"id": i, "text": t, "importance": 1} for i, t in
                 enumerate(["Il aime le football", "Il a un chat nommé Pixel", "Il travaille comme plombier"])]
        self.assertEqual(C.select_facts(facts, "mon chat est malade", budget=40)[0], "Il a un chat nommé Pixel")

    def test_parse_facts(self):
        self.assertEqual(C.parse_facts('```json\n["Il s\'appelle Marc", "ok"]\n```'), ["Il s'appelle Marc"])
        self.assertEqual(C.parse_facts("- Il adore la musique rock\n- court"), ["Il adore la musique rock"])
        self.assertEqual(C.parse_facts("[]"), [])


class TestMemory(unittest.TestCase):
    def test_maintain(self):
        with tempfile.TemporaryDirectory() as t:
            s = make_store(t)
            pid = s.create_persona({"name": "Léa"})
            llm = SmartLlm()
            for i in range(20):
                s.add_message(pid, "user" if i % 2 == 0 else "assistant", f"message {i}")
            r = C.maintain(s, llm, pid)
            self.assertEqual(r["facts_added"], 2)                  # « ok » est trop court : filtré
            self.assertFalse(r["summarized"])                      # 6 messages anciens seulement
            for i in range(20, 32):
                s.add_message(pid, "user" if i % 2 == 0 else "assistant", f"message {i}")
            r = C.maintain(s, llm, pid)
            self.assertTrue(r["summarized"])
            self.assertIn("football", s.get_state(pid)["summary"])
            n = len(llm.calls)
            C.maintain(s, llm, pid)
            self.assertEqual(len(llm.calls), n)                    # rien de neuf : aucun appel inutile

    def test_maintain_without_brain(self):
        with tempfile.TemporaryDirectory() as t:
            s = make_store(t)
            pid = s.create_persona({"name": "Léa"})
            for i in range(30):
                s.add_message(pid, "user" if i % 2 == 0 else "assistant", f"m{i}")
            self.assertEqual(C.maintain(s, SmartLlm(ok=False), pid), {"facts_added": 0, "summarized": False})


class TestProactive(unittest.TestCase):
    P = C.persona_data({"name": "Léa", "user_name": "Marc", "proactive": True, "greet_hour": "08:30",
                        "quiet_from": "22:30", "checkin_hours": 24, "max_per_day": 2})

    def test_greeting_then_silence_until_reply(self):
        now = at(10)
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        self.assertEqual(C.decide_proactive(self.P, {}, None, now), "greeting")
        st = {"greeted_day": day, "proactive_day": day, "proactive_count": 1, "last_proactive_ts": now}
        self.assertIsNone(C.decide_proactive(self.P, st, None, now + 3600))     # pas de harcèlement
        self.assertIsNone(C.decide_proactive(self.P, {}, now - 60, now))        # a déjà parlé ce matin

    def test_quiet_hours_and_cap(self):
        self.assertIsNone(C.decide_proactive(self.P, {}, None, at(7, 0)))
        self.assertIsNone(C.decide_proactive(self.P, {}, None, at(23, 0)))
        off = dict(self.P, proactive=False)
        self.assertIsNone(C.decide_proactive(off, {}, None, at(10)))
        now = at(10)
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        st = {"proactive_day": day, "proactive_count": 2}
        self.assertIsNone(C.decide_proactive(self.P, st, None, now))

    def test_checkin_after_absence(self):
        now = at(15)
        user_ts = now - 30 * 3600
        st = {"greeted_day": "2000-01-01", "last_proactive_ts": user_ts - 100}
        # le matin, il a déjà reçu un bonjour la veille : le 'greeting' du jour passe en premier
        self.assertEqual(C.decide_proactive(self.P, st, user_ts, now), "greeting")
        st["greeted_day"] = time.strftime("%Y-%m-%d", time.localtime(now))
        self.assertEqual(C.decide_proactive(self.P, st, user_ts, now), "checkin")

    def test_important_date(self):
        now = at(10)
        t = time.localtime(now)
        p = dict(self.P, important_dates=f"{t.tm_mday:02d}/{t.tm_mon:02d} Anniversaire de Paul")
        self.assertEqual(C.decide_proactive(p, {}, None, now), "date")
        text, ai = C.proactive_text("date", p, [], now, None, C.important_today(p, now))
        self.assertIn("Anniversaire de Paul", text)
        self.assertFalse(ai)

    def test_text_generation(self):
        txt, ai = C.proactive_text("greeting", self.P, [], at(10), SmartLlm())
        self.assertTrue(ai)
        txt, ai = C.proactive_text("greeting", self.P, [], at(10), SmartLlm(ok=False))
        self.assertFalse(ai)
        self.assertIn("Marc", txt)


class TestAgent(unittest.TestCase):
    def test_agent_sends_one_unanswered_message(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t)
            s = C.CompanionStore(e.db)
            pid = s.create_persona({"name": "Léa", "user_name": "Marc", "proactive": True, "greet_hour": "00:00",
                                    "quiet_from": "23:59"})
            if time.localtime().tm_hour == 23 and time.localtime().tm_min == 59:
                self.skipTest("fenêtre de silence")
            r1 = e.run_agent("companion", {})
            self.assertEqual(len(r1.events), 1)
            self.assertEqual(r1.events[0].level, "alerte")
            self.assertEqual(s.get_messages(pid)[-1]["proactive"], 1)
            r2 = e.run_agent("companion", {})
            self.assertEqual(r2.events, [])                          # reste sans réponse : on n'insiste pas

    def test_sync_mission(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t)
            a = e.agent("companion")
            sync_companion_mission(e.db, a, True)
            ms = [m for m in e.db.list_missions() if m["agent"] == "companion"]
            self.assertEqual((len(ms), ms[0]["enabled"], ms[0]["interval_s"]), (1, True, 900))
            sync_companion_mission(e.db, a, False)
            self.assertFalse(e.db.get_mission(ms[0]["id"])["enabled"])
            sync_companion_mission(e.db, a, True)
            self.assertTrue(e.db.get_mission(ms[0]["id"])["enabled"])
            self.assertEqual(len([m for m in e.db.list_missions() if m["agent"] == "companion"]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
