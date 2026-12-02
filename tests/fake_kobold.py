"""DOUBLE DE TEST UNIQUEMENT (jamais utilisé par l'application).

Imite l'API de KoboldCpp pour vérifier automatiquement le code de FANIX sans GPU ni modèle.
La vraie validation reste un essai avec KoboldCpp et ton modèle.
"""
import argparse
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=5001)
args, _ = ap.parse_known_args()

if os.environ.get("FAKE_FAIL") == "corrupt":
    print("[10604] Failed to extract VCRUNTIME140.dll: decompression resulted in return code -3!", flush=True)
    sys.exit(1)

if os.environ.get("FAKE_FAIL") == "oom":
    print("ggml_vulkan: 0 = AMD Radeon Test (RADV) | uma: 0", flush=True)
    print("ggml_vulkan: Device memory allocation of size 123 failed: out of memory", flush=True)
    sys.exit(1)

for line in ["Welcome to KoboldCpp (fake test double)",
             "ggml_vulkan: 0 = AMD Radeon RX Test (RADV NAVI) | uma: 0 | fp16: 1",
             "llama_model_loader: loaded meta data with 30 key-value pairs",
             "load_tensors: loading model tensors",
             "load_tensors: offloaded 33/33 layers to GPU",
             "llama_context: n_ctx = 4096",
             f"Starting Kobold API on port {args.port} at http://127.0.0.1:{args.port}/api/"]:
    print(line, flush=True)
    time.sleep(0.15)

ABORT = set()
REPLY = ["Bonjour", " depuis", " le", " moteur", " de", " test", "."]


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj):
        raw = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/api/v1/model":
            self._json({"result": "koboldcpp/fake-model"})
        else:
            self.send_error(404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/api/extra/abort":
            ABORT.add(body.get("genkey"))
            return self._json({"success": "true"})
        if self.path not in ("/api/extra/generate/stream", "/v1/chat/completions"):
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        native = self.path.endswith("/stream")
        slow = "LENT" in json.dumps(body)
        pieces = list(REPLY) if not slow else ["x"] * 400
        try:
            for p in pieces:
                if body.get("genkey") in ABORT:
                    break
                if native:
                    self.wfile.write(b"event: message\ndata: " + json.dumps({"token": p}).encode() + b"\n\n")
                else:
                    ch = {"choices": [{"delta": {"content": p}}]}
                    self.wfile.write(b"data: " + json.dumps(ch).encode() + b"\n\n")
                self.wfile.flush()
                time.sleep(0.03 if not slow else 0.02)
            if not native:
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


class S(ThreadingHTTPServer):
    daemon_threads = True


S(("127.0.0.1", args.port), H).serve_forever()
