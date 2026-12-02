"""Client HTTP pour KoboldCpp (API locale) : état, génération en streaming, annulation."""
import http.client
import json
import threading
import uuid
from typing import Iterator, Optional

from . import prompts


class EngineError(Exception):
    """Erreur de communication avec le moteur (message en français)."""


class CancelToken:
    """Permet d'interrompre une génération depuis un autre thread."""

    def __init__(self) -> None:
        self._ev = threading.Event()
        self._conn: Optional[http.client.HTTPConnection] = None
        self._hook = None

    def is_set(self) -> bool:
        return self._ev.is_set()

    def attach(self, conn, hook=None) -> None:
        self._conn, self._hook = conn, hook

    def cancel(self) -> None:
        self._ev.set()
        if self._hook:
            threading.Thread(target=self._hook, daemon=True).start()
        if self._conn:
            try:
                self._conn.close()
            except Exception:
                pass


class KoboldClient:
    def __init__(self, host: str = "127.0.0.1", port: int = 5001):
        self.host = host
        self.port = int(port)

    def set_port(self, port: int) -> None:
        self.port = int(port)

    # --- requêtes simples ---------------------------------------------
    def _json(self, method: str, path: str, body: Optional[dict] = None, timeout: float = 5.0) -> dict:
        conn = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        try:
            headers = {"Content-Type": "application/json"} if body is not None else {}
            conn.request(method, path, json.dumps(body) if body is not None else None, headers)
            resp = conn.getresponse()
            raw = resp.read()
            if resp.status != 200:
                raise EngineError(f"Le moteur a répondu HTTP {resp.status} sur {path}.")
            return json.loads(raw.decode("utf-8", "replace") or "{}")
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise EngineError(f"Impossible de joindre le moteur sur le port {self.port} ({e}).") from e
        finally:
            conn.close()

    def is_alive(self) -> bool:
        try:
            self._json("GET", "/api/v1/model", timeout=2.0)
            return True
        except EngineError:
            return False

    def model_name(self) -> str:
        try:
            return str(self._json("GET", "/api/v1/model", timeout=3.0).get("result", ""))
        except EngineError:
            return ""

    def abort(self, genkey: str) -> None:
        try:
            self._json("POST", "/api/extra/abort", {"genkey": genkey}, timeout=3.0)
        except EngineError:
            pass

    # --- génération ----------------------------------------------------
    def stream(self, template: str, system: str, messages: list[dict], params: dict,
               cancel: Optional[CancelToken] = None, no_think: bool = False) -> Iterator[str]:
        """Génère la réponse morceau par morceau (vrai streaming SSE depuis KoboldCpp)."""
        ctx = int(params["context_size"])
        max_tokens = int(params["max_tokens"])
        genkey = "FANIX" + uuid.uuid4().hex[:12]
        if template == "auto":
            path = "/v1/chat/completions"
            body = {
                "messages": prompts.chat_messages(system, messages, ctx, max_tokens),
                "max_tokens": max_tokens, "temperature": params["temperature"],
                "top_p": params["top_p"], "stream": True,
            }
            native = False
        else:
            path = "/api/extra/generate/stream"
            body = {
                "prompt": prompts.build_prompt(template, system, messages, ctx, max_tokens, no_think),
                "max_context_length": ctx, "max_length": max_tokens,
                "temperature": params["temperature"], "top_p": params["top_p"],
                "top_k": params["top_k"], "rep_pen": params["rep_pen"],
                "stop_sequence": prompts.stop_sequences(template),
                "genkey": genkey, "quiet": True,
            }
            native = True

        conn = http.client.HTTPConnection(self.host, self.port, timeout=600)
        if cancel:
            cancel.attach(conn, lambda: self.abort(genkey))
        try:
            try:
                conn.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
                resp = conn.getresponse()
            except (OSError, http.client.HTTPException) as e:
                if cancel and cancel.is_set():
                    return
                raise EngineError(
                    f"Impossible de joindre le moteur sur le port {self.port}. "
                    f"Est-il toujours démarré ? ({e})") from e
            if resp.status != 200:
                detail = resp.read(300).decode("utf-8", "replace")
                raise EngineError(f"Le moteur a refusé la requête (HTTP {resp.status}) : {detail}")
            while True:
                try:
                    line = resp.readline()
                except (OSError, http.client.HTTPException, ValueError) as e:
                    if cancel and cancel.is_set():
                        return
                    raise EngineError(f"Connexion avec le moteur interrompue ({e}).") from e
                if not line:
                    return
                text = line.decode("utf-8", "replace").strip()
                if not text.startswith("data:"):
                    continue
                data = text[5:].strip()
                if data == "[DONE]":
                    return
                try:
                    obj = json.loads(data)
                except ValueError:
                    continue
                if native:
                    piece = obj.get("token", "")
                else:
                    choices = obj.get("choices") or [{}]
                    piece = (choices[0].get("delta") or {}).get("content") or ""
                if piece:
                    yield piece
                if cancel and cancel.is_set():
                    return
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def complete(self, template: str, system: str, messages: list[dict], params: dict,
                 no_think: bool = False) -> str:
        return "".join(self.stream(template, system, messages, params, no_think=no_think))


def params_from_config(cfg) -> dict:
    return {k: cfg[k] for k in ("context_size", "max_tokens", "temperature", "top_p", "top_k", "rep_pen")}
