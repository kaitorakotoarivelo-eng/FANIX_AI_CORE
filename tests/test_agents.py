import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw                                   # noqa: E402

from fanix import commands, netutil, websearch                     # noqa: E402
from fanix.agents import (AgentManager, AgentResult, Agent, Context, Event, Permission,  # noqa: E402
                          PermissionDenied, PermissionStore)
from fanix.agents import desktop, network, vision                  # noqa: E402
from fanix.agents.analyst import AnalystAgent, to_num              # noqa: E402
from fanix.agents.brief import BriefAgent, build_briefing          # noqa: E402
from fanix.agents.desktop import ACTIONS, DesktopAgent, check_folder_safe  # noqa: E402
from fanix.agents.network import NetworkAgent, parse_arp           # noqa: E402
from fanix.agents.reminder import ReminderAgent, parse_when        # noqa: E402
from fanix.agents.research import ResearchAgent                    # noqa: E402
from fanix.agents.registry import all_agents                       # noqa: E402
from fanix.agents.system import SystemAgent                        # noqa: E402
from fanix.agents.vision import VisionAgent, trigger_percent       # noqa: E402
from fanix.agents.webwatch import WebWatchAgent                    # noqa: E402
from fanix.audit import Journal                                    # noqa: E402
from fanix.config import Config                                    # noqa: E402
from fanix.db import Database                                      # noqa: E402
from fanix.llmgate import LlmUnavailable                           # noqa: E402
from fanix.missions import create_mission                          # noqa: E402
from fanix.netutil import Http, HttpError, Response, html_to_text, parse_feed  # noqa: E402
from fanix.scheduler import Scheduler, make_context_factory        # noqa: E402


class FakeLlm:
    def __init__(self, answer="Résumé de test.", ok=True):
        self.answer, self.ok, self.calls = answer, ok, []

    def available(self):
        return self.ok

    def ask(self, system, user, max_tokens=300, timeout=90):
        if not self.ok:
            raise LlmUnavailable("hors ligne")
        self.calls.append(user)
        return self.answer


class Env:
    def __init__(self, tmp: str, llm=None, grant=True, http=None, approve=True):
        d = Path(tmp)
        self.dir = d
        self.cfg = Config(d / "c.json")
        self.db = Database(d / "x.db")
        self.journal = Journal(d / "j.jsonl")
        self.manager = AgentManager(self.journal, PermissionStore(d / "p.json"))
        for a in all_agents():
            self.manager.register(a)
            if grant:
                for p in a.required_permissions:
                    self.manager.store.grant(a.id, p)
        self.manager.approver = (lambda *a: approve) if approve is not None else None
        self.llm = llm or FakeLlm(ok=False)
        self.http = http or Http(allow_private=True)
        self.engine = SimpleNamespace(state="stopped")
        self.stop = threading.Event()
        self.make_ctx = make_context_factory(self.cfg, self.db, self.journal, self.http, self.llm, self.engine,
                                             self.manager, d, self.stop)
        self.events = []
        self.sched = Scheduler(self.db, self.manager, self.cfg, self.journal, self.make_ctx,
                               on_event=self.events.append)

    def agent(self, aid):
        return self.manager.get(aid)

    def run_agent(self, aid, params, state=None, **extra):
        a = self.agent(aid)
        m = {"id": 1, "agent": aid, "title": "t", "params": params, "state": state or {}, "interval_s": 0,
             "next_run": None, "forced": False, **extra}
        return a.run(m, self.make_ctx(a))


# ---------------------------------------------------------------- serveur HTTP de test
ROUTES: dict = {}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        r = ROUTES.get(self.path)
        if r is None:
            self.send_response(404)
            self.end_headers()
            return
        body, ctype = r if isinstance(r, tuple) else (r, "text/html; charset=utf-8")
        body = body.encode() if isinstance(body, str) else body
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class WebCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()


def rss(*titles):
    items = "".join(f"<item><guid>{t}</guid><title>{t}</title><link>http://x/{t}</link>"
                    f"<description>Texte sur {t}</description></item>" for t in titles)
    return (f'<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>{items}</channel></rss>',
            "application/rss+xml")


def jpeg(boxes=()):
    im = Image.new("RGB", (320, 240), (40, 40, 40))
    d = ImageDraw.Draw(im)
    for b in boxes:
        d.rectangle(b, fill=(250, 250, 250))
    buf = io.BytesIO()
    im.save(buf, "JPEG")
    return buf.getvalue(), "image/jpeg"


# ---------------------------------------------------------------- tests
class TestStoreScheduler(unittest.TestCase):
    def test_store(self):
        with tempfile.TemporaryDirectory() as t:
            db = Database(Path(t) / "x.db")
            mid = db.add_mission("a", "M", {"k": 1}, 60)
            self.assertEqual(db.get_mission(mid)["params"], {"k": 1})
            self.assertEqual(len(db.due_missions(time.time() + 1)), 1)
            db.update_mission(mid, state={"s": 2}, enabled=False)
            self.assertEqual(db.due_missions(time.time() + 1), [])
            db.add_event("a", "info", "i")
            db.add_event("a", "alerte", "al")
            self.assertEqual(db.count_unread(), 1)       # seules les alertes/erreurs comptent
            db.mark_events_read()
            self.assertEqual(db.count_unread(), 0)
            for i in range(5):
                db.add_event("a", "info", str(i))
            db.prune(max_events=3)
            self.assertEqual(len(db.list_events()), 3)

    def test_scheduler_runs_errors_and_once(self):
        calls = []

        class Boom(Agent):
            id, name = "boom", "Boom"
            def run(self, mission, ctx):
                calls.append(1)
                raise RuntimeError("panne")

        class Ok(Agent):
            id, name = "ok", "Ok"
            def run(self, mission, ctx):
                return AgentResult("fait", [Event("coucou", "", "alerte")], {"n": mission["state"].get("n", 0) + 1},
                                   disable=mission["interval_s"] == 0)

        with tempfile.TemporaryDirectory() as t:
            e = Env(t)
            e.manager.register(Boom())
            e.manager.register(Ok())
            ok = e.db.add_mission("ok", "ok", {}, 60)
            boom = e.db.add_mission("boom", "boom", {}, 60)
            once = e.db.add_mission("ok", "une fois", {}, 0, next_run=time.time() - 1)
            self.assertEqual(e.sched.tick(), 3)
            m = e.db.get_mission(ok)
            self.assertEqual(m["state"], {"n": 1})
            self.assertGreater(m["next_run"], time.time() + 50)
            b = e.db.get_mission(boom)
            self.assertEqual((b["errors"], b["last_status"]), (1, "erreur"))
            self.assertGreater(b["next_run"], time.time() + 100)           # recul après échec
            self.assertFalse(e.db.get_mission(once)["enabled"])            # mission unique terminée
            self.assertEqual(e.sched.tick(), 0)                            # rien n'est dû
            self.assertTrue(any(ev["level"] == "erreur" for ev in e.events))
            e.cfg.update(agents_paused=True)
            e.db.update_mission(ok, next_run=time.time() - 1)
            self.assertEqual(e.sched.tick(), 0)                            # en pause
            e.sched.run_now(ok)
            self.assertEqual(e.sched.tick(), 1)                            # le lancement manuel reste possible
            self.assertEqual(len(calls), 1)

    def test_missing_permission_is_reported_once(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t, grant=False)
            mid = e.db.add_mission("webwatch", "W", {"sources": "http://x"}, 60)
            e.sched.execute(mid)
            e.db.update_mission(mid, next_run=time.time() - 1)
            e.sched.execute(mid)
            self.assertEqual(sum(1 for ev in e.events if "autorisation" in ev["title"]), 1)
            self.assertEqual(e.db.get_mission(mid)["last_status"], "permission")

    def test_background_thread(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t)
            e.db.add_mission("reminder", "R", {"message": "m", "when": "dans 0 minutes", "repeat": "une seule fois"}, 0,
                             next_run=time.time() - 1)
            e.sched.start()
            for _ in range(40):
                if e.events:
                    break
                time.sleep(0.1)
            e.sched.stop()
            self.assertTrue(e.events)


class TestNetutil(WebCase):
    def test_private_blocked(self):
        self.assertTrue(netutil.is_private_host("127.0.0.1"))
        with self.assertRaises(HttpError):
            Http().get(self.base + "/x")
        ROUTES["/x"] = "ok"
        self.assertEqual(Http(allow_private=True).get(self.base + "/x").body, b"ok")
        with self.assertRaises(HttpError):
            Http(allow_private=True).get("ftp://example.com/x")

    def test_parsers(self):
        items = parse_feed(rss("a", "b")[0].encode())
        self.assertEqual([i["title"] for i in items], ["a", "b"])
        atom = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>1</id><title>T1</title><link href="http://l"/></entry></feed>'
        self.assertEqual(parse_feed(atom)[0]["link"], "http://l")
        self.assertIsNone(parse_feed(b"<html><body>pas un flux</body></html>"))
        title, text = html_to_text("<html><head><title>Ti</title></head><body><script>x=1</script><p>Bonjour monde</p></body></html>")
        self.assertEqual(title, "Ti")
        self.assertIn("Bonjour monde", text)
        self.assertNotIn("x=1", text)


DDG_HTML = """
<div class="result results_links"><h2 class="result__title"><a rel="nofollow" class="result__a"
 href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fa&amp;rut=abc">Titre A</a></h2>
 <a class="result__snippet" href="x">Un extrait <b>important</b> sur A</a></div>
<div class="result"><h2><a class="result__a" href="https://example.net/b">Titre B</a></h2>
 <a class="result__snippet" href="x">Extrait B</a></div>
<div class="result"><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fa">Doublon</a></div>
"""
PAGE = "<html><body><p>" + "Contenu détaillé et utile de la page. " * 12 + "</p></body></html>"


class FakeWeb:
    def __init__(self, ddg_ok=True):
        self.ddg_ok = ddg_ok

    def _r(self, body, url="u"):
        return Response(200, {"content-type": "text/html"}, body.encode(), url)

    def post_form(self, url, form, **kw):
        if not self.ddg_ok:
            raise HttpError("bloqué")
        return self._r(DDG_HTML)

    def get(self, url, **kw):
        if "wikipedia.org/w/api.php" in url and "list=search" in url:
            return self._r(json.dumps({"query": {"search": [{"title": "Radeon RX 580", "snippet": "carte <span>graphique</span>"}]}}))
        if "wikipedia.org/w/api.php" in url:
            return self._r(json.dumps({"query": {"pages": {"1": {"title": "Radeon RX 580", "extract": "La RX 580 est une carte. " * 20}}}}))
        return self._r(PAGE, url)


class TestWebsearch(unittest.TestCase):
    def test_parse_and_context(self):
        hits = websearch.parse_ddg(DDG_HTML)
        self.assertEqual([h.url for h in hits], ["https://example.org/a", "https://example.net/b"])
        self.assertEqual(hits[0].snippet, "Un extrait important sur A")
        ctx = websearch.gather_web_context("test", FakeWeb(), n=2)
        self.assertEqual(len(ctx.sources), 2)
        self.assertIn("[1] Titre A", ctx.text)

    def test_wikipedia_fallback(self):
        ctx = websearch.gather_web_context("rx 580", FakeWeb(ddg_ok=False), n=1)
        self.assertEqual(ctx.sources[0][0], "Radeon RX 580 (Wikipédia)")
        self.assertIn("RX 580 est une carte", ctx.text)

    def test_needs_web(self):
        for q in ("dernière nouvelle de Haïti", "prix du PS5 maintenant ?", "météo demain", "qui est le président"):
            self.assertTrue(websearch.needs_web(q), q)
        for q in ("explique-moi la photosynthèse", "écris un poème sur la mer", "bonjour"):
            self.assertFalse(websearch.needs_web(q), q)


class TestWebWatch(WebCase):
    def test_feed_baseline_then_new(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t, llm=FakeLlm("Deux nouveautés."))
            ROUTES["/f.xml"] = rss("a", "b")
            p = {"sources": self.base + "/f.xml", "keywords": "", "summarize": True}
            r1 = e.run_agent("webwatch", p)
            self.assertEqual([ev.title for ev in r1.events], ["Surveillance initialisée"])
            ROUTES["/f.xml"] = rss("a", "b", "c", "d")
            e.engine.state = "ready"
            r2 = e.run_agent("webwatch", p, r1.state)
            titles = [ev.title for ev in r2.events]
            self.assertEqual(titles[:2], ["c", "d"])
            self.assertIn("Résumé des nouveautés", titles)
            r3 = e.run_agent("webwatch", p, r2.state)
            self.assertEqual(r3.events, [])                       # plus rien de nouveau

    def test_keywords_make_alerts(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t)
            ROUTES["/k.xml"] = rss("x")
            p = {"sources": self.base + "/k.xml", "keywords": "radeon", "summarize": False}
            r1 = e.run_agent("webwatch", p)
            ROUTES["/k.xml"] = rss("x", "Nouvelle Radeon annoncée", "Autre sujet")
            r2 = e.run_agent("webwatch", p, r1.state)
            self.assertEqual([(ev.title, ev.level) for ev in r2.events], [("Nouvelle Radeon annoncée", "alerte")])

    def test_page_change_and_price(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t)
            ROUTES["/p.html"] = "<p>Produit : carte graphique de test, état neuf garanti</p><p>Prix : 199,90 €</p>"
            p = {"sources": self.base + "/p.html", "price_regex": r"([0-9]+,[0-9]{2}) ?€", "keywords": ""}
            r1 = e.run_agent("webwatch", p)
            ROUTES["/p.html"] = "<p>Produit : carte graphique de test, état neuf garanti</p><p>Prix : 179,90 €</p><p>Promotion exceptionnelle ce week-end</p>"
            r2 = e.run_agent("webwatch", p, r1.state)
            titles = [ev.title for ev in r2.events]
            self.assertTrue(any(x.startswith("Page modifiée") for x in titles))
            val = [ev for ev in r2.events if ev.title.startswith("Valeur")][0]
            self.assertIn("199,90  →  179,90", val.body)

    def test_all_sources_down_raises(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t)
            with self.assertRaises(RuntimeError):
                e.run_agent("webwatch", {"sources": self.base + "/absent"})
            self.assertTrue(e.agent("webwatch").validate({"sources": "pas une url"}))


class TestResearch(unittest.TestCase):
    def test_with_and_without_llm(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t, llm=FakeLlm("Réponse synthétisée [1]."), http=FakeWeb())
            r = e.run_agent("research", {"question": "prix rx 580", "sources_count": "2", "save_report": True})
            ev = r.events[0]
            self.assertIn("Réponse synthétisée", ev.body)
            self.assertIn("Sources :", ev.body)
            self.assertTrue(Path(ev.data["path"]).is_file())
            e2 = Env(t + "/b" if False else t, llm=FakeLlm(ok=False), http=FakeWeb())
            r2 = e2.run_agent("research", {"question": "q", "sources_count": "2", "save_report": False})
            self.assertIn("sans synthèse", r2.summary)
            self.assertIn("Le cerveau n'est pas connecté", r2.events[0].body)


ARP_WIN = """
Interface : 192.168.1.20 --- 0x7
  Adresse Internet      Adresse physique      Type
  192.168.1.1           aa-bb-cc-dd-ee-01     dynamique
  192.168.1.23          aa-bb-cc-dd-ee-02     dynamique
  192.168.1.255         ff-ff-ff-ff-ff-ff     statique
  224.0.0.22            01-00-5e-00-00-16     statique
  10.0.0.5              aa-bb-cc-dd-ee-03     dynamique
"""


class StubNet(NetworkAgent):
    def __init__(self):
        self.up, self.lat, self.dns_ok, self.devices = True, 20.0, True, {}

    def probe(self, targets):
        return [self.lat if self.up else None for _ in targets]

    def dns(self, name):
        return 5.0 if self.dns_ok else None

    def scan(self):
        return dict(self.devices)


class TestNetwork(unittest.TestCase):
    P = {"targets": "1.1.1.1:53", "dns_name": "example.com", "latency_warn_ms": 300, "fail_threshold": 3,
         "scan_lan": False, "scan_every_min": 10}

    def run_cycle(self, a, e, st):
        return a.run({"id": 1, "params": self.P, "state": st, "interval_s": 30}, e.make_ctx(a))

    def test_outage_and_recovery(self):
        with tempfile.TemporaryDirectory() as t:
            e, a = Env(t), StubNet()
            st, titles = {}, []
            for up in (True, False, False, False, False, True):
                a.up = up
                r = self.run_cycle(a, e, st)
                st = r.state
                titles += [ev.title for ev in r.events]
            self.assertEqual(titles, ["Internet coupé", "Connexion rétablie"])
            self.assertIn("disponibilité", r.summary)

    def test_dns_and_latency(self):
        with tempfile.TemporaryDirectory() as t:
            e, a = Env(t), StubNet()
            a.dns_ok = False
            r = self.run_cycle(a, e, {})
            self.assertEqual([ev.title for ev in r.events], ["DNS défaillant"])
            a.dns_ok, a.lat, st, titles = True, 900.0, r.state, []
            for _ in range(4):
                r = self.run_cycle(a, e, st)
                st = r.state
                titles += [ev.title for ev in r.events]
            self.assertEqual(titles.count("Latence élevée"), 1)       # une seule alerte, pas de spam

    def test_new_device(self):
        with tempfile.TemporaryDirectory() as t:
            e, a = Env(t), StubNet()
            p = dict(self.P, scan_lan=True)
            a.devices = {"aa:aa": "192.168.1.5"}
            r1 = a.run({"id": 1, "params": p, "state": {}, "interval_s": 30}, e.make_ctx(a))
            self.assertEqual(r1.events[0].title, "Réseau local analysé")
            st = r1.state
            st["last_scan"] = 0
            a.devices = {"aa:aa": "192.168.1.5", "bb:bb": "192.168.1.9"}
            r2 = a.run({"id": 1, "params": p, "state": st, "interval_s": 30}, e.make_ctx(a))
            self.assertEqual([ev.title for ev in r2.events], ["Nouvel appareil sur le réseau"])

    def test_parse_arp_and_probe(self):
        import ipaddress
        found = parse_arp(ARP_WIN, ipaddress.ip_network("192.168.1.0/24"))
        self.assertEqual(found, {"aa:bb:cc:dd:ee:01": "192.168.1.1", "aa:bb:cc:dd:ee:02": "192.168.1.23"})
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        self.assertIsNotNone(network.tcp_probe("127.0.0.1", port))
        srv.close()
        self.assertIsNone(network.tcp_probe("127.0.0.1", port, timeout=0.5))
        self.assertTrue(NetworkAgent().validate({"targets": "pas valide"}))


class TestVision(WebCase):
    def test_motion_flow(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t)
            a = e.agent("vision")
            p = {"camera_url": self.base + "/cam.jpg", "sensitivity": 60, "cooldown_s": 60, "save_snapshots": True}
            ROUTES["/cam.jpg"] = jpeg()
            r1 = e.run_agent("vision", p)
            self.assertEqual(r1.events, [])
            r2 = e.run_agent("vision", p)
            self.assertEqual(r2.events, [])                       # image identique
            ROUTES["/cam.jpg"] = jpeg([(50, 40, 250, 200)])       # grand objet qui apparaît
            r3 = e.run_agent("vision", p)
            self.assertEqual(r3.events[0].title, "Mouvement détecté")
            self.assertTrue(Path(r3.events[0].data["path"]).is_file())
            ROUTES["/cam.jpg"] = jpeg()
            r4 = e.run_agent("vision", p)
            self.assertEqual(r4.events, [])                       # délai anti-répétition
            self.assertGreater(trigger_percent(10), trigger_percent(90))

    def test_camera_offline(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t)
            p = {"camera_url": self.base + "/absente.jpg"}
            st, titles = {}, []
            for _ in range(4):
                r = e.run_agent("vision", p, st)
                st = r.state
                titles += [ev.title for ev in r.events]
            self.assertEqual(titles, ["Caméra injoignable"])


class TestDesktop(unittest.TestCase):
    def make_files(self, d: Path):
        old = time.time() - 7200
        for n in ("photo.JPG", "cv.pdf", "film.mkv", "truc.xyz", "dl.crdownload", "notes.txt"):
            (d / n).write_text("x")
            os.utime(d / n, (old, old))
        (d / "recent.png").write_text("x")                        # trop récent : ignoré

    def test_organize_undo(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t)
            box = Path(t) / "Telechargements"
            box.mkdir()
            self.make_files(box)
            p = {"action": ACTIONS[3], "target": str(box), "older_than_min": 30}
            r = e.run_agent("desktop", p)
            self.assertIn("5 fichier", r.summary)
            self.assertTrue((box / "Images" / "photo.JPG").is_file())
            self.assertTrue((box / "Autres" / "truc.xyz").is_file())
            self.assertTrue((box / "recent.png").is_file())
            self.assertTrue((box / "dl.crdownload").is_file())
            e.run_agent("desktop", {"action": ACTIONS[4], "target": ""})
            self.assertTrue((box / "photo.JPG").is_file())
            self.assertFalse((box / "Images" / "photo.JPG").exists())

    def test_refused_when_not_approved(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t, approve=False)
            box = Path(t) / "dl"
            box.mkdir()
            self.make_files(box)
            with self.assertRaises(PermissionDenied):
                e.run_agent("desktop", {"action": ACTIONS[3], "target": str(box), "older_than_min": 0})
            self.assertTrue((box / "cv.pdf").is_file())
            e2 = Env(t + "/", approve=None)
            with self.assertRaises(PermissionDenied):
                e2.run_agent("desktop", {"action": ACTIONS[3], "target": str(box), "older_than_min": 0})

    def test_safety_and_open(self):
        self.assertTrue(check_folder_safe(Path("/")))
        self.assertTrue(check_folder_safe(Path.home()))
        self.assertTrue(check_folder_safe(Path("/nonexistent_dir_xyz")))
        a = DesktopAgent()
        self.assertTrue(a.validate({"action": ACTIONS[0], "target": "C:/x/script.bat"}))
        self.assertFalse(a.validate({"action": ACTIONS[0], "target": "C:/x/app.exe"}))
        self.assertTrue(a.validate({"action": ACTIONS[2], "target": "file:///etc/passwd"}))
        with tempfile.TemporaryDirectory() as t:
            e = Env(t)
            exe = Path(t) / "app.exe"
            exe.write_text("x")
            opened = []
            e.agent("desktop").opener = lambda kind, target: opened.append((kind, target))
            e.run_agent("desktop", {"action": ACTIONS[0], "target": str(exe)})
            e.run_agent("desktop", {"action": ACTIONS[2], "target": "https://example.com"})
            self.assertEqual(opened, [("file", str(exe)), ("url", "https://example.com")])
            DesktopAgent.opener = staticmethod(desktop.default_opener)


CSV = "Date;Produit;Montant\n2026-01-01;A;1 200,50\n2026-01-02;B;300,00\n2026-01-03;A;150,25\n2026-01-04;C;5 000,00\n"


class TestAnalyst(unittest.TestCase):
    def test_csv_analysis(self):
        self.assertEqual(to_num("1 234,56 €"), 1234.56)
        self.assertEqual(to_num("1,234.56"), 1234.56)
        with tempfile.TemporaryDirectory() as t:
            e = Env(t, llm=FakeLlm("Commentaire test."))
            e.engine.state = "ready"
            f = Path(t) / "ventes.csv"
            f.write_text(CSV, encoding="utf-8")
            p = {"csv_path": str(f), "column": "Montant", "group_by": "Produit", "threshold_above": "4000",
                 "comment": True, "report": True}
            r = e.run_agent("analyst", p)
            body = r.events[0].body
            self.assertIn("somme 6 650,75", body)
            self.assertIn("A 1 350,75", body)
            self.assertIn("Commentaire IA : Commentaire test.", body)
            self.assertTrue(any(ev.level == "alerte" for ev in r.events))
            self.assertTrue(Path(r.events[0].data["path"]).read_text(encoding="utf-8").count("<rect") >= 3)
            r2 = e.run_agent("analyst", p, r.state)
            self.assertEqual((r2.summary, r2.events), ("Fichier inchangé", []))
            r3 = e.run_agent("analyst", p, r.state, forced=True)
            self.assertTrue(r3.events)
            with self.assertRaises(ValueError):
                e.run_agent("analyst", dict(p, column="Inconnue"))
            with self.assertRaises(FileNotFoundError):
                e.run_agent("analyst", {"csv_path": str(Path(t) / "absent.csv")})


class TestSystemReminderBrief(unittest.TestCase):
    def test_system_alert_cooldown(self):
        class Low(SystemAgent):
            free = 2.0
            def free_gb(self, path):
                return self.free
        with tempfile.TemporaryDirectory() as t:
            e = Env(t)
            a = Low()
            p = {"disk_path": "/", "disk_min_gb": 10, "ram_min_mb": 1}
            run = lambda st: a.run({"id": 1, "params": p, "state": st, "interval_s": 300}, e.make_ctx(a))
            r1 = run({})
            self.assertEqual([ev.level for ev in r1.events], ["alerte"])
            r2 = run(r1.state)
            self.assertEqual(r2.events, [])
            Low.free = 50.0
            r3 = run(r2.state)
            self.assertEqual([ev.level for ev in r3.events], ["info"])

    def test_reminder(self):
        now = time.time()
        self.assertAlmostEqual(parse_when("dans 30 minutes", now), now + 1800, delta=1)
        self.assertAlmostEqual(parse_when("dans 2 h", now), now + 7200, delta=1)
        self.assertGreater(parse_when("08:00", now), now)
        self.assertIsNotNone(parse_when("2030-12-25 09:00"))
        self.assertIsNone(parse_when("n'importe quoi"))
        a = ReminderAgent()
        self.assertTrue(a.validate({"message": "m", "when": "bof"}))
        interval, nxt = a.schedule_for({"when": "dans 5 minutes", "repeat": "chaque jour"}, 0)
        self.assertEqual(interval, 86400)
        with tempfile.TemporaryDirectory() as t:
            e = Env(t)
            m = {"id": 1, "params": {"message": "Pain", "when": "x"}, "state": {}, "interval_s": 86400,
                 "next_run": now - 3 * 86400 - 10}
            r = a.run(m, e.make_ctx(a))
            self.assertGreater(r.next_run, now)
            self.assertLessEqual(r.next_run, now + 86400)
            self.assertEqual(r.events[0].level, "alerte")

    def test_brief(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t, llm=FakeLlm("Journée calme."))
            e.engine.state = "ready"
            e.db.add_event("network", "alerte", "Internet coupé")
            e.db.add_event("webwatch", "info", "x")
            mid = e.db.add_mission("webwatch", "Ma veille", {}, 60)
            e.db.update_mission(mid, last_status="erreur")
            text, counts = build_briefing(e.db)
            self.assertEqual(counts, {"alerts": 1, "errors": 0, "outages": 1})
            self.assertIn("Missions à vérifier : Ma veille", text)
            a = BriefAgent()
            r = a.run({"id": 2, "params": {"hour": "08:00", "summarize": True}, "state": {}, "interval_s": 86400,
                       "next_run": time.time() - 10}, e.make_ctx(a))
            self.assertIn("Résumé IA : Journée calme.", r.events[0].body)
            self.assertGreater(r.next_run, time.time())


class TestCommands(unittest.TestCase):
    def svc(self, e):
        return SimpleNamespace(agents=e.manager, db=e.db, cfg=e.cfg, engine=e.engine, make_ctx=e.make_ctx)

    def test_commands(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t, http=FakeWeb(), llm=FakeLlm("Synthèse [1]."))
            s = self.svc(e)
            self.assertTrue(commands.is_command("/web test"))
            self.assertFalse(commands.is_command("/inconnu"))
            self.assertFalse(commands.is_command("bonjour"))
            self.assertIn("/web", commands.handle("/aide", s))
            self.assertIn("Synthèse [1].", commands.handle("/web rx 580", s))
            self.assertIn("Utilisation", commands.handle("/rappel pas de message", s))
            self.assertIn("Rappel enregistré", commands.handle("/rappel dans 10 minutes | sortir le pain", s))
            self.assertEqual(len(e.db.list_missions()), 1)
            out = commands.handle("/agents", s)
            self.assertIn("FANIX WEB WATCH", out)
            self.assertIn("sortir le pain", out)
            self.assertIn("Disque", commands.handle("/systeme", s))
            self.assertIn("Bilan", commands.handle("/briefing", s))

    def test_create_mission_validation(self):
        with tempfile.TemporaryDirectory() as t:
            e = Env(t)
            wa = e.agent("webwatch")
            mid, errs = create_mission(e.db, wa, "", {"sources": ""}, 10)
            self.assertIsNone(mid)
            self.assertGreaterEqual(len(errs), 3)
            mid, errs = create_mission(e.db, wa, "Veille", {"sources": "https://a.fr/feed"}, 600)
            self.assertEqual(errs, [])
            self.assertIsNotNone(e.db.get_mission(mid)["next_run"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
