import struct
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fanix import prompts, tuning                      # noqa: E402
from fanix.config import Config                         # noqa: E402
from fanix.downloader import DownloadError, download    # noqa: E402
from fanix.engine import EngineManager                  # noqa: E402
from fanix.client import KoboldClient                   # noqa: E402
from fanix.gguf import GGUFError, read_info             # noqa: E402
from fanix.think import split_think                     # noqa: E402


def _s(x: str) -> bytes:
    b = x.encode()
    return struct.pack("<Q", len(b)) + b


def write_gguf(path: Path, arch: str, name: str, layers: int, embd: int, heads: int, kv: int,
               ctx: int, template: str, size: int) -> None:
    kvs = []

    def add(key, vt, payload):
        kvs.append(_s(key) + struct.pack("<I", vt) + payload)
    add("general.architecture", 8, _s(arch))
    add("general.name", 8, _s(name))
    add(f"{arch}.block_count", 4, struct.pack("<I", layers))
    add(f"{arch}.embedding_length", 4, struct.pack("<I", embd))
    add(f"{arch}.attention.head_count", 4, struct.pack("<I", heads))
    add(f"{arch}.attention.head_count_kv", 4, struct.pack("<I", kv))
    add(f"{arch}.context_length", 4, struct.pack("<I", ctx))
    add("tokenizer.ggml.tokens", 9, struct.pack("<IQ", 8, 3) + _s("a") + _s("b") + _s("c"))
    add("tokenizer.ggml.scores", 9, struct.pack("<IQ", 6, 3) + struct.pack("<3f", 0, 0, 0))
    add("tokenizer.chat_template", 8, _s(template))
    with open(path, "wb") as f:
        f.write(b"GGUF" + struct.pack("<IQQ", 3, 0, len(kvs)) + b"".join(kvs))
        f.truncate(size)  # fichier creux : taille réaliste sans occuper le disque


QWEN25 = dict(arch="qwen2", name="Qwen2.5 7B Instruct", layers=28, embd=3584, heads=28, kv=4, ctx=32768,
              template="{% for m in messages %}<|im_start|>{{m.role}}\n{% endfor %}", size=int(4.68e9))
QWEN35 = dict(arch="qwen35", name="Qwen3.5 9B", layers=32, embd=4096, heads=16, kv=4, ctx=32768,
              template="<|im_start|>assistant\n<think>\n", size=int(5.7e9))
LLAMA = dict(arch="llama", name="Llama 3.1 8B", layers=32, embd=4096, heads=32, kv=8, ctx=131072,
             template="<|start_header_id|>", size=int(4.9e9))


def cfg_for(d: Path, spec: dict, **kw) -> Config:
    p = d / "m.gguf"
    write_gguf(p, **spec)
    c = Config(d / "c.json")
    c.update(model_path=str(p), **kw)
    return c


class TestGGUF(unittest.TestCase):
    def test_read_info(self):
        with tempfile.TemporaryDirectory() as t:
            c = cfg_for(Path(t), QWEN25)
            i = read_info(c["model_path"])
            self.assertEqual((i.arch, i.n_layers, i.n_head_kv, i.head_dim), ("qwen2", 28, 4, 128))
            self.assertEqual(i.size_bytes, int(4.68e9))
            self.assertIn("<|im_start|>", i.chat_template)

    def test_invalid(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "x.gguf"
            p.write_bytes(b"pas un gguf")
            with self.assertRaises(GGUFError):
                read_info(str(p))


class TestTuning(unittest.TestCase):
    def test_qwen25_8gb_all_on_gpu(self):
        with tempfile.TemporaryDirectory() as t:
            p = tuning.make_plan(cfg_for(Path(t), QWEN25, vram_mb=8192))
            self.assertEqual(p.gpu_layers, 99)
            self.assertEqual(p.context_size, 4096)
            self.assertEqual(p.template, "chatml")
            self.assertFalse(p.thinking_capable)

    def test_qwen25_4gb_partial(self):
        with tempfile.TemporaryDirectory() as t:
            p = tuning.make_plan(cfg_for(Path(t), QWEN25, vram_mb=4096))
            self.assertFalse(p.fits_gpu)
            self.assertTrue(8 <= p.gpu_layers < 28, p.gpu_layers)
            self.assertTrue(any("ne tient pas" in n for n in p.notes))

    def test_qwen35_8gb_tight(self):
        with tempfile.TemporaryDirectory() as t:
            p = tuning.make_plan(cfg_for(Path(t), QWEN35, vram_mb=8192))
            self.assertTrue(p.thinking_capable)
            self.assertEqual(p.template, "chatml")
            self.assertGreater(p.gpu_layers, 20)
            self.assertLessEqual(p.context_size, 4096)

    def test_llama_template(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(tuning.make_plan(cfg_for(Path(t), LLAMA, vram_mb=8192)).template, "llama3")

    def test_cpu_mode(self):
        with tempfile.TemporaryDirectory() as t:
            p = tuning.make_plan(cfg_for(Path(t), QWEN25, gpu_mode="cpu"))
            self.assertEqual(p.gpu_layers, 0)

    def test_unknown_vram_is_cautious(self):
        with tempfile.TemporaryDirectory() as t:
            p = tuning.make_plan(cfg_for(Path(t), QWEN25))   # vram_mb=0, pas de GPU détectable ici
            self.assertEqual(p.vram_mb, 4096)

    def test_engine_uses_plan(self):
        with tempfile.TemporaryDirectory() as t:
            c = cfg_for(Path(t), QWEN25, vram_mb=4096)
            c.update(engine_path=str(Path(t) / "k.exe"))
            e = EngineManager(c, KoboldClient())
            e.prepare()
            cmd = e.build_command()
            layers = int(cmd[cmd.index("--gpulayers") + 1])
            self.assertLess(layers, 28)
            tpl, no_think, params = e.gen_settings()
            self.assertEqual(tpl, "chatml")
            self.assertFalse(no_think)
            self.assertEqual(params["context_size"], e.plan.context_size)

    def test_qwen3_disables_thinking(self):
        with tempfile.TemporaryDirectory() as t:
            c = cfg_for(Path(t), QWEN35, vram_mb=8192)
            e = EngineManager(c, KoboldClient())
            e.prepare()
            tpl, no_think, _ = e.gen_settings()
            self.assertTrue(no_think)
            prompt = prompts.build_prompt(tpl, "S", [{"role": "user", "content": "a"}], 2048, 256, no_think)
            self.assertTrue(prompt.endswith("<|im_start|>assistant\n<think>\n\n</think>\n\n"))
            c.update(think_mode="hide")
            self.assertFalse(e.gen_settings()[1])


class TestThink(unittest.TestCase):
    def test_split(self):
        self.assertEqual(split_think("<think>hmm</think>\n\nBonjour"), ("Bonjour", False))
        self.assertEqual(split_think("<think>je réfléchis"), ("", True))
        self.assertEqual(split_think("Salut <think>x</think> toi")[0], "Salut  toi")
        self.assertEqual(split_think("Normal"), ("Normal", False))


class _H(BaseHTTPRequestHandler):
    body = b"MZ" + b"\0" * 5000

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)


class TestDownloader(unittest.TestCase):
    def _serve(self, body):
        _H.body = body
        srv = HTTPServer(("127.0.0.1", 0), _H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_address[1]}/k.exe"

    def test_ok_with_progress(self):
        with tempfile.TemporaryDirectory() as t:
            seen = []
            url = self._serve(b"MZ" + b"\0" * 5000)
            dest = download(url, Path(t) / "engine" / "k.exe", lambda d, n: seen.append((d, n)), min_size=1000)
            self.assertTrue(dest.is_file())
            self.assertEqual(seen[-1][0], 5002)
            self.assertFalse(dest.with_suffix(".exe.part").exists())

    def test_too_small_and_not_exe(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(DownloadError):
                download(self._serve(b"MZ" + b"\0" * 10), Path(t) / "a.exe", min_size=1000)
            with self.assertRaises(DownloadError):
                download(self._serve(b"<html>" + b"\0" * 5000), Path(t) / "b.exe", min_size=1000)
            self.assertFalse((Path(t) / "b.exe").exists())

    def test_truncated_download_rejected(self):
        class Short(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "10000")
                self.end_headers()
                self.wfile.write(b"MZ" + b"\0" * 3000)   # moins que annoncé, puis fermeture

        srv = HTTPServer(("127.0.0.1", 0), Short)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(DownloadError):
                download(f"http://127.0.0.1:{srv.server_address[1]}/k.exe", Path(t) / "k.exe", min_size=1000)
            self.assertFalse((Path(t) / "k.exe").exists())
            self.assertFalse((Path(t) / "k.exe.part").exists())

    def test_network_error(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(DownloadError):
                download("http://127.0.0.1:1/x.exe", Path(t) / "c.exe")


if __name__ == "__main__":
    unittest.main(verbosity=2)
