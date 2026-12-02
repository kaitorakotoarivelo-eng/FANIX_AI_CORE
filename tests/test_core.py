import json
import os
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FAKE = ROOT / "tests" / "fake_kobold.py"

from fanix import prompts                                   # noqa: E402
from fanix.agents import AgentManager, Agent, Permission, PermissionDenied, PermissionStore  # noqa: E402
from fanix.audit import Journal                             # noqa: E402
from fanix.client import CancelToken, EngineError, KoboldClient, params_from_config  # noqa: E402
from fanix.config import Config                             # noqa: E402
from fanix.db import Database                               # noqa: E402
from fanix.engine import ERROR, READY, STOPPED, EngineManager  # noqa: E402
from fanix.localapi import LocalAPI                         # noqa: E402


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_engine_wrapper(d: Path, env_prefix: str = "") -> Path:
    exe = d / "koboldcpp"
    exe.write_text(f'#!/bin/sh\n{env_prefix}exec {sys.executable} "{FAKE}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    return exe


def make_cfg(d: Path, **kw) -> Config:
    cfg = Config(d / "config.json")
    model = d / "modele.gguf"
    model.write_bytes(b"GGUF" + b"\0" * 64)
    cfg.update(model_path=str(model), engine_path=str(make_engine_wrapper(d)), port=free_port(), auto_tune=False, **kw)
    return cfg


class TestConfigDb(unittest.TestCase):
    def test_config_roundtrip_and_corrupt(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "c.json"
            c = Config(p)
            c.update(model_path="X.gguf", context_size=8192)
            c2 = Config(p)
            self.assertEqual(c2["model_path"], "X.gguf")
            self.assertEqual(c2["context_size"], 8192)
            p.write_text("{pas du json")
            c3 = Config(p)
            self.assertEqual(c3["context_size"], 4096)
            self.assertTrue((Path(t) / "c.json.bad").exists())

    def test_db(self):
        with tempfile.TemporaryDirectory() as t:
            db = Database(Path(t) / "x.db")
            cid = db.create_conversation("Test")
            db.add_message(cid, "user", "salut")
            db.add_message(cid, "assistant", "bonjour")
            self.assertEqual([m["role"] for m in db.get_messages(cid)], ["user", "assistant"])
            db.rename_conversation(cid, "Renommée")
            self.assertEqual(db.list_conversations()[0]["title"], "Renommée")
            mid = db.add_memory("J'aime le café")
            self.assertEqual(len(db.list_memory()), 1)
            db.delete_memory(mid)
            self.assertEqual(db.list_memory(), [])
            db.delete_conversation(cid)
            self.assertEqual(db.get_messages(cid), [])  # suppression en cascade
            # persistance après réouverture
            cid2 = db.create_conversation("Persistante")
            db.add_message(cid2, "user", "x")
            db.close()
            db2 = Database(Path(t) / "x.db")
            self.assertEqual(len(db2.get_messages(cid2)), 1)


class TestPrompts(unittest.TestCase):
    def test_llama3_format(self):
        p = prompts.build_prompt("llama3", "SYS", [{"role": "user", "content": "Salut"}], 4096, 512)
        self.assertNotIn("<|begin_of_text|>", p)
        self.assertTrue(p.startswith("<|start_header_id|>system<|end_header_id|>\n\nSYS<|eot_id|>"))
        self.assertTrue(p.endswith("<|start_header_id|>assistant<|end_header_id|>\n\n"))

    def test_trimming_keeps_latest(self):
        msgs = [{"role": "user", "content": f"message {i} " + "x" * 500} for i in range(100)]
        p = prompts.build_prompt("llama3", "SYS", msgs, 2048, 512)
        self.assertIn("message 99", p)
        self.assertNotIn("message 0 ", p)
        self.assertLess(len(p), 2048 * 4)

    def test_chatml(self):
        p = prompts.build_prompt("chatml", "S", [{"role": "user", "content": "a"}], 4096, 512)
        self.assertIn("<|im_start|>user\na<|im_end|>", p)


class TestClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.cfg = make_cfg(Path(cls.dir.name))
        cls.eng = EngineManager(cls.cfg, KoboldClient(port=cls.cfg["port"]))
        cls.eng.start()
        for _ in range(100):
            if cls.eng.state in (READY, ERROR):
                break
            time.sleep(0.1)
        assert cls.eng.state == READY, cls.eng.message
        cls.client = cls.eng.client

    @classmethod
    def tearDownClass(cls):
        cls.eng.stop()
        cls.dir.cleanup()

    def test_streaming_native(self):
        chunks = list(self.client.stream("llama3", "SYS", [{"role": "user", "content": "hi"}],
                                         params_from_config(self.cfg)))
        self.assertGreater(len(chunks), 3)  # vrai streaming : plusieurs morceaux
        self.assertEqual("".join(chunks), "Bonjour depuis le moteur de test.")

    def test_streaming_openai(self):
        out = self.client.complete("auto", "SYS", [{"role": "user", "content": "hi"}],
                                   params_from_config(self.cfg))
        self.assertEqual(out, "Bonjour depuis le moteur de test.")

    def test_cancel(self):
        token = CancelToken()
        got = []
        t0 = time.time()
        for piece in self.client.stream("llama3", "S", [{"role": "user", "content": "LENT"}],
                                        params_from_config(self.cfg), token):
            got.append(piece)
            if len(got) == 5:
                token.cancel()
        self.assertLess(len(got), 100)
        self.assertLess(time.time() - t0, 4)

    def test_dead_engine_error(self):
        c = KoboldClient(port=free_port())
        self.assertFalse(c.is_alive())
        with self.assertRaises(EngineError):
            list(c.stream("llama3", "S", [{"role": "user", "content": "x"}], params_from_config(self.cfg)))


class TestEngine(unittest.TestCase):
    def test_build_command(self):
        with tempfile.TemporaryDirectory() as t:
            cfg = make_cfg(Path(t))
            e = EngineManager(cfg, KoboldClient())
            cmd = e.build_command()
            self.assertIn("--usevulkan", cmd)
            self.assertEqual(cmd[cmd.index("--gpulayers") + 1], "99")
            cfg.update(gpu_mode="cpu", threads=6)
            cmd = e.build_command()
            self.assertIn("--usecpu", cmd)
            self.assertNotIn("--usevulkan", cmd)
            self.assertEqual(cmd[cmd.index("--threads") + 1], "6")

    def test_validate(self):
        with tempfile.TemporaryDirectory() as t:
            cfg = Config(Path(t) / "c.json")
            self.assertEqual(len(EngineManager(cfg, KoboldClient()).validate()), 2)

    def test_lifecycle(self):
        with tempfile.TemporaryDirectory() as t:
            cfg = make_cfg(Path(t))
            states = []
            e = EngineManager(cfg, KoboldClient(port=cfg["port"]),
                              on_state=lambda s, m, p: states.append((s, m, p)))
            e.start()
            for _ in range(100):
                if e.state in (READY, ERROR):
                    break
                time.sleep(0.1)
            self.assertEqual(e.state, READY, e.message)
            progress = [p for _, _, p in states]
            self.assertEqual(progress, sorted(progress))
            self.assertEqual(progress[-1], 100)
            self.assertIn("AMD Radeon RX Test", e.gpu_name)
            self.assertTrue(any("33/33" in m for _, m, _ in states))
            proc = e.proc
            e.stop()
            self.assertEqual(e.state, STOPPED)
            self.assertIsNotNone(proc.poll())
            self.assertFalse(e.client.is_alive())

    def test_oom_gives_hint(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            cfg = make_cfg(d)
            make_engine_wrapper(d, "FAKE_FAIL=oom ")
            e = EngineManager(cfg, KoboldClient(port=cfg["port"]))
            e.start()
            for _ in range(100):
                if e.state == ERROR:
                    break
                time.sleep(0.1)
            self.assertEqual(e.state, ERROR)
            self.assertIn("Mémoire insuffisante", e.message)

    def test_corrupt_engine_detected_and_quarantined(self):
        from fanix.engine import quarantine_engine
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            cfg = make_cfg(d)
            exe = make_engine_wrapper(d, "FAKE_FAIL=corrupt ")
            e = EngineManager(cfg, KoboldClient(port=cfg["port"]))
            e.start()
            for _ in range(100):
                if e.state == ERROR:
                    break
                time.sleep(0.1)
            self.assertEqual(e.state, ERROR)
            self.assertEqual(e.failure_kind, "corrupt")
            self.assertIn("corrompu", e.message)
            moved = quarantine_engine(str(exe))
            self.assertTrue(moved.name.endswith(".corrupt"))
            self.assertFalse(exe.exists())
            self.assertTrue(moved.exists())              # réversible : rien n'est supprimé

    def test_adopts_running_engine(self):
        with tempfile.TemporaryDirectory() as t:
            cfg = make_cfg(Path(t))
            e1 = EngineManager(cfg, KoboldClient(port=cfg["port"]))
            e1.start()
            for _ in range(100):
                if e1.state == READY:
                    break
                time.sleep(0.1)
            e2 = EngineManager(cfg, KoboldClient(port=cfg["port"]))
            e2.start()
            self.assertEqual(e2.state, READY)
            self.assertFalse(e2.owns_process)
            e2.stop()                      # ne doit PAS tuer le moteur des autres
            self.assertTrue(e1.client.is_alive())
            e1.stop()


class _Dummy(Agent):
    id, name = "dummy", "Agent de test"

    def run(self, task, manager):
        return "ok"


class TestAgents(unittest.TestCase):
    def test_permissions(self):
        with tempfile.TemporaryDirectory() as t:
            j = Journal(Path(t) / "j.jsonl")
            m = AgentManager(j, PermissionStore(Path(t) / "p.json"))
            m.register(_Dummy())
            with self.assertRaises(PermissionDenied):          # rien d'accordé par défaut
                m.authorize("dummy", Permission.READ_FILES, "lire")
            m.store.grant("dummy", Permission.READ_FILES)
            m.authorize("dummy", Permission.READ_FILES, "lire")  # non sensible : OK
            m.store.grant("dummy", Permission.RUN_COMMANDS)
            with self.assertRaises(PermissionDenied):          # sensible sans approbation
                m.authorize("dummy", Permission.RUN_COMMANDS, "cmd")
            m.approver = lambda a, act, d: True
            m.authorize("dummy", Permission.RUN_COMMANDS, "cmd")
            m.approver = lambda a, act, d: False
            with self.assertRaises(PermissionDenied):
                m.authorize("dummy", Permission.RUN_COMMANDS, "cmd")
            log = "\n".join(j.tail())
            self.assertIn("refus", log)
            self.assertIn("autorise", log)


class TestLocalApi(unittest.TestCase):
    def test_api(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            cfg = make_cfg(d, api_port=free_port())
            client = KoboldClient(port=cfg["port"])
            eng = EngineManager(cfg, client)
            eng.start()
            for _ in range(100):
                if eng.state == READY:
                    break
                time.sleep(0.1)
            j = Journal(d / "j.jsonl")
            api = LocalAPI(cfg, eng, client, AgentManager(j, PermissionStore(d / "p.json")), j)
            self.assertTrue(api.start())
            base = f"http://127.0.0.1:{cfg['api_port']}"
            try:
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(base + "/v1/status")
                self.assertEqual(cm.exception.code, 401)
                hdr = {"Authorization": f"Bearer {cfg['api_token']}", "Content-Type": "application/json"}
                st = json.load(urllib.request.urlopen(urllib.request.Request(base + "/v1/status", headers=hdr)))
                self.assertEqual(st["etat"], "ready")
                req = urllib.request.Request(base + "/v1/chat", headers=hdr, method="POST",
                                             data=json.dumps({"messages": [{"role": "user", "content": "hi"}]}).encode())
                self.assertEqual(json.load(urllib.request.urlopen(req))["reponse"],
                                 "Bonjour depuis le moteur de test.")
            finally:
                api.stop()
                eng.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
