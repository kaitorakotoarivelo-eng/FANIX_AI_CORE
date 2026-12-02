"""Accès partagé au cerveau pour les agents : jamais bloquant pour la discussion, jamais obligatoire."""
import threading

from .client import EngineError, KoboldClient
from .think import split_think


class LlmUnavailable(Exception):
    pass


class LlmGate:
    def __init__(self, engine, client: KoboldClient, lock: threading.Lock):
        self.engine, self.client, self.lock = engine, client, lock

    def available(self) -> bool:
        return self.engine.state == "ready"

    def ask(self, system: str, user: str, max_tokens: int = 300, timeout: float = 90) -> str:
        if not self.available():
            raise LlmUnavailable("Le cerveau n'est pas connecté.")
        if not self.lock.acquire(timeout=timeout):
            raise LlmUnavailable("Le cerveau est occupé (discussion en cours).")
        try:
            tpl, no_think, params = self.engine.gen_settings()
            params = dict(params, max_tokens=max_tokens, temperature=0.3)
            text = self.client.complete(tpl, system, [{"role": "user", "content": user}], params, no_think)
            return split_think(text)[0].strip()
        except EngineError as e:
            raise LlmUnavailable(str(e)) from e
        finally:
            self.lock.release()
