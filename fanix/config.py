"""Configuration JSON (mémorise le modèle, le moteur et les réglages)."""
import json
import os
import secrets
import threading
from pathlib import Path
from typing import Any

from .paths import data_dir

DEFAULT_SYSTEM_PROMPT = (
    "Tu es FANIX, un assistant IA qui tourne localement sur l'ordinateur de l'utilisateur. "
    "Tu réponds en français, sauf si on te demande une autre langue. "
    "Tu es clair, honnête et direct. Si tu ne sais pas quelque chose, tu le dis."
)

DEFAULTS: dict[str, Any] = {
    "model_path": "",
    "engine_path": "",
    "gpu_mode": "vulkan",          # "vulkan" (GPU AMD) ou "cpu"
    "gpu_layers": 99,              # 99 = tout sur le GPU (utilisé si le réglage auto est coupé)
    "vulkan_device": "",           # vide = automatique ; sinon "0", "1"...
    "context_size": 4096,
    "threads": 0,                  # 0 = automatique
    "flash_attention": False,
    "port": 5001,
    "extra_args": "",
    "load_timeout": 600,           # secondes max pour charger le modèle
    "prompt_template": "detect",   # detect (selon le modèle) | llama3 | chatml | auto
    "auto_tune": True,             # règle couches GPU et contexte selon le modèle et la VRAM
    "vram_mb": 0,                  # 0 = détection automatique
    "think_mode": "off",           # off (désactivée) | hide (masquée) | show (affichée)
    "recent_models": [],
    "agents_paused": False,        # met tous les agents en pause
    "notifications": True,         # notifications Windows pour les alertes
    "tray_on_close": True,         # fermer la fenêtre garde FANIX actif dans la zone de notification
    "auto_start_engine": False,    # démarrer le cerveau automatiquement au lancement
    "web_mode": "auto",            # auto | always | never : recherche web dans le chat
    "system_prompt": DEFAULT_SYSTEM_PROMPT,
    "temperature": 0.8,
    "top_p": 0.9,
    "top_k": 40,
    "rep_pen": 1.1,
    "max_tokens": 512,
    "api_enabled": False,
    "api_port": 5055,
    "api_token": "",
}


class Config:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else data_dir() / "config.json"
        self._lock = threading.RLock()
        self.data: dict[str, Any] = dict(DEFAULTS)
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("format invalide")
        except (OSError, ValueError):
            # fichier corrompu : on le garde de côté et on repart des valeurs par défaut
            try:
                self.path.replace(self.path.with_suffix(".json.bad"))
            except OSError:
                pass
            return
        with self._lock:
            for k, v in loaded.items():
                if k in DEFAULTS:
                    self.data[k] = v

    def save(self) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def update(self, **kwargs: Any) -> None:
        with self._lock:
            for k, v in kwargs.items():
                if k not in DEFAULTS:
                    raise KeyError(k)
                self.data[k] = v
        self.save()

    def ensure_api_token(self) -> str:
        if not self.data.get("api_token"):
            self.update(api_token=secrets.token_urlsafe(24))
        return self.data["api_token"]
