"""API locale de FANIX (127.0.0.1 uniquement, jeton obligatoire) pour les futurs agents."""
import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

from .client import EngineError


class LocalAPI:
    def __init__(self, cfg, engine, client, agents, journal):
        self.cfg, self.engine, self.client = cfg, engine, client
        self.agents, self.journal = agents, journal
        self._server: Optional[ThreadingHTTPServer] = None
        self.error = ""

    @property
    def running(self) -> bool:
        return self._server is not None

    def start(self) -> bool:
        if self._server:
            return True
        token = self.cfg.ensure_api_token()
        api = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # silence
                pass

            def _send(self, code: int, obj: dict) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _authed(self) -> bool:
                got = self.headers.get("Authorization", "")
                if hmac.compare_digest(got, f"Bearer {token}"):
                    return True
                api.journal.log("api_refus", chemin=self.path, raison="jeton invalide")
                self._send(401, {"erreur": "Jeton invalide."})
                return False

            def do_GET(self):
                if not self._authed():
                    return
                if self.path == "/v1/status":
                    self._send(200, {"etat": api.engine.state, "message": api.engine.message,
                                     "modele": api.client.model_name() if api.engine.state == "ready" else ""})
                elif self.path == "/v1/agents":
                    self._send(200, {"agents": [{"id": a.id, "nom": a.name} for a in api.agents.list_agents()]})
                else:
                    self._send(404, {"erreur": "Inconnu."})

            def do_POST(self):
                if not self._authed():
                    return
                if self.path != "/v1/chat":
                    return self._send(404, {"erreur": "Inconnu."})
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    body = json.loads(self.rfile.read(n).decode("utf-8"))
                    msgs = [{"role": m["role"], "content": str(m["content"])} for m in body["messages"]]
                except (ValueError, KeyError, TypeError):
                    return self._send(400, {"erreur": "Corps invalide : {\"messages\": [{role, content}]}"})
                if api.engine.state != "ready":
                    return self._send(503, {"erreur": "Le cerveau n'est pas connecté."})
                tpl, no_think, params = api.engine.gen_settings()
                if isinstance(body.get("max_tokens"), int):
                    params["max_tokens"] = min(body["max_tokens"], 2048)
                api.journal.log("api_chat", messages=len(msgs))
                try:
                    text = api.client.complete(tpl, api.cfg["system_prompt"], msgs, params, no_think)
                except EngineError as e:
                    return self._send(502, {"erreur": str(e)})
                self._send(200, {"reponse": text})

        try:
            self._server = ThreadingHTTPServer(("127.0.0.1", int(self.cfg["api_port"])), Handler)
        except OSError as e:
            self._server, self.error = None, f"API locale non démarrée : {e}"
            return False
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.journal.log("api_demarree", port=int(self.cfg["api_port"]))
        return True

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
