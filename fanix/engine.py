"""Gestion du moteur KoboldCpp : détection, lancement, suivi du chargement, arrêt."""
import collections
import os
import re
import shlex
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from . import tuning
from .client import KoboldClient
from .paths import app_dir

STOPPED, STARTING, LOADING, READY, ERROR = "stopped", "starting", "loading", "ready", "error"

CORRUPT_NEEDLES = ("failed to extract", "decompression resulted", "failed to load python",
                   "could not load pyinstaller", "failed to open pyinstaller", "cannot open pyinstaller")
CORRUPT_HINT = ("Le fichier KoboldCpp est corrompu (copie ou téléchargement incomplet) ou bloqué par "
                "l'antivirus. FANIX peut en télécharger une copie neuve.")

ERROR_HINTS = [
    (("out of memory", "failed to allocate", "vk::outofdevicememory", "outofdevicememory",
      "unable to allocate", "cudamalloc failed"),
     "Mémoire insuffisante : baisse le nombre de couches GPU (ex. 24), réduis le contexte à 2048, "
     "ou passe en mode CPU dans les paramètres."),
    (("address already in use", "only one usage of each socket", "port is already in use"),
     "Le port est déjà utilisé par un autre programme. Change le port dans les paramètres "
     "ou ferme l'autre KoboldCpp."),
    (("failed to load model", "unable to load model", "error loading model", "invalid magic",
      "not a gguf", "failed to open"),
     "Le fichier modèle n'a pas pu être lu : vérifie qu'il est complet (.gguf) et pas corrompu."),
    (("unrecognized arguments", "unknown argument"),
     "Cette version de KoboldCpp ne reconnaît pas un des réglages : essaie une version plus récente."),
]


class EngineManager:
    def __init__(self, cfg, client: KoboldClient,
                 on_state: Optional[Callable[[str, str, int], None]] = None,
                 on_log: Optional[Callable[[str], None]] = None):
        self.cfg = cfg
        self.client = client
        self.on_state = on_state
        self.on_log = on_log
        self.proc: Optional[subprocess.Popen] = None
        self.state = STOPPED
        self.message = ""
        self.progress = 0
        self.gpu_name = ""
        self.owns_process = False
        self.log_tail: collections.deque[str] = collections.deque(maxlen=200)
        self._stopping = False
        self.failure_kind = ""   # "corrupt" si le programme KoboldCpp lui-même est abîmé
        self._gen = 0  # identifie le lancement courant
        self.plan = None          # tuning.Plan du modèle courant
        self.overrides: dict = {}  # réglages calculés par le réglage automatique

    # --- détection -----------------------------------------------------
    @staticmethod
    def find_engine(extra_dirs: Optional[list[Path]] = None) -> Optional[Path]:
        dirs = [app_dir(), app_dir() / "engine", Path.cwd()]
        home = Path.home()
        dirs += [home / "Downloads", home / "Desktop", home / "Documents", home / "koboldcpp", home]
        if os.name == "nt":
            for drive in "CDEF":
                dirs += [Path(f"{drive}:/koboldcpp"), Path(f"{drive}:/KoboldCpp"), Path(f"{drive}:/")]
        dirs += extra_dirs or []
        # les dossiers eux-mêmes, puis un niveau de sous-dossiers (ex. Downloads\koboldcpp)
        expanded: list[Path] = []
        for d in dirs:
            expanded.append(d)
            try:
                if d.is_dir() and d != Path(d.anchor):
                    expanded += [s for s in d.iterdir() if s.is_dir() and "koboldcpp" in s.name.lower()]
            except OSError:
                pass
        for d in expanded:
            try:
                if not d.is_dir():
                    continue
                for f in sorted(d.glob("koboldcpp*")):
                    if not f.is_file():
                        continue
                    if os.name == "nt":
                        if f.suffix.lower() == ".exe":
                            return f
                    elif f.suffix.lower() not in (".zip", ".py", ".md", ".txt") and os.access(f, os.X_OK):
                        return f
            except OSError:
                continue
        return None

    def validate(self) -> list[str]:
        problems = []
        model = Path(self.cfg["model_path"]) if self.cfg["model_path"] else None
        if not model or not model.is_file():
            problems.append("Aucun modèle sélectionné (ou fichier introuvable). "
                            "Clique sur « Sélectionner mon modèle ».")
        elif model.suffix.lower() != ".gguf":
            problems.append("Le fichier choisi n'est pas un .gguf.")
        eng = Path(self.cfg["engine_path"]) if self.cfg["engine_path"] else None
        if not eng or not eng.is_file():
            problems.append("KoboldCpp est introuvable. Choisis le fichier koboldcpp.exe "
                            "(ou lance INSTALLER.bat pour le télécharger).")
        return problems

    def eff(self, key: str):
        """Valeur effective d'un réglage : calculée par le réglage auto, sinon celle de la config."""
        return self.overrides.get(key, self.cfg[key])

    def prepare(self) -> None:
        """Analyse le modèle et calcule les réglages adaptés au PC."""
        self.plan = tuning.make_plan(self.cfg, tune=bool(self.cfg["auto_tune"]))
        self.overrides = {}
        if self.cfg["auto_tune"] and self.plan.n_layers:
            self.overrides = {"gpu_layers": self.plan.gpu_layers, "context_size": self.plan.context_size}

    def gen_settings(self) -> tuple[str, bool, dict]:
        """(format de discussion, réflexion désactivée ?, paramètres de génération)."""
        tpl = self.cfg["prompt_template"]
        if tpl == "detect":
            tpl = self.plan.template if self.plan else "auto"
        capable = bool(self.plan and self.plan.thinking_capable)
        no_think = capable and tpl == "chatml" and self.cfg["think_mode"] == "off"
        params = {k: self.cfg[k] for k in ("max_tokens", "temperature", "top_p", "top_k", "rep_pen")}
        params["context_size"] = int(self.eff("context_size"))
        return tpl, no_think, params

    def build_command(self) -> list[str]:
        c = self.cfg
        cmd = [str(c["engine_path"]), "--model", str(c["model_path"]),
               "--host", "127.0.0.1", "--port", str(int(c["port"])),
               "--contextsize", str(int(self.eff("context_size"))), "--skiplauncher"]
        if c["gpu_mode"] == "cpu":
            cmd.append("--usecpu")
        else:
            cmd.append("--usevulkan")
            if str(c["vulkan_device"]).strip():
                cmd.append(str(c["vulkan_device"]).strip())
            cmd += ["--gpulayers", str(int(self.eff("gpu_layers")))]
        if int(c["threads"]) > 0:
            cmd += ["--threads", str(int(c["threads"]))]
        if c["flash_attention"]:
            cmd.append("--flashattention")
        if str(c["extra_args"]).strip():
            cmd += shlex.split(str(c["extra_args"]), posix=(os.name != "nt"))
        return cmd

    # --- état ----------------------------------------------------------
    def _set(self, state: str, message: str, progress: Optional[int] = None) -> None:
        self.state = state
        self.message = message
        if progress is not None:
            self.progress = progress
        if self.on_state:
            self.on_state(state, message, self.progress)

    def _bump(self, progress: int, message: str) -> None:
        if self.state in (STARTING, LOADING) and progress >= self.progress:
            self._set(LOADING, message, progress)

    # --- lancement -----------------------------------------------------
    def start(self) -> None:
        if self.state in (STARTING, LOADING):
            return
        self.client.set_port(int(self.cfg["port"]))
        if self.cfg["model_path"] and Path(self.cfg["model_path"]).is_file():
            self.prepare()
        self._stopping = False
        self.failure_kind = ""
        self.log_tail.clear()
        self.progress = 0
        self.gpu_name = ""
        if self.client.is_alive():  # un moteur tourne déjà sur ce port : on s'y connecte
            self.owns_process = False
            self._set(READY, "Moteur déjà actif sur ce port : connecté.", 100)
            return
        problems = self.validate()
        if problems:
            self._set(ERROR, " ".join(problems), 0)
            return
        cmd = self.build_command()
        self._emit_log("$ " + " ".join(f'"{a}"' if " " in a else a for a in cmd))
        kwargs: dict = dict(stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            text=True, encoding="utf-8", errors="replace", bufsize=1,
                            cwd=str(Path(self.cfg["engine_path"]).parent))
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        else:
            kwargs["start_new_session"] = True
        self._set(STARTING, "Lancement du moteur…", 5)
        try:
            self.proc = subprocess.Popen(cmd, **kwargs)
        except OSError as e:
            self.proc = None
            self._set(ERROR, f"Impossible de lancer KoboldCpp : {e}", 0)
            return
        self.owns_process = True
        self._gen += 1
        gen = self._gen
        threading.Thread(target=self._reader, args=(self.proc, gen), daemon=True).start()
        threading.Thread(target=self._waiter, args=(self.proc, gen), daemon=True).start()

    def _emit_log(self, line: str) -> None:
        self.log_tail.append(line)
        if self.on_log:
            self.on_log(line)

    def _reader(self, proc: subprocess.Popen, gen: int) -> None:
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.rstrip()
            if not line:
                continue
            self._emit_log(line)
            if gen == self._gen:
                self._parse(line)
        proc.wait()
        try:
            proc.stdout.close()
        except Exception:
            pass
        if gen == self._gen and not self._stopping and self.state != STOPPED:
            self._set(ERROR, self._failure_message(proc.returncode), 0)

    def _parse(self, line: str) -> None:
        low = line.lower()
        m = re.search(r"ggml_vulkan:\s*\d+\s*=\s*(.+?)\s*[(|]", line)
        if m and not self.gpu_name:
            self.gpu_name = m.group(1).strip()
            self._bump(self.progress, f"GPU détecté : {self.gpu_name}")
        m = re.search(r"offloaded\s+(\d+)\s*/\s*(\d+)\s+layers", low)
        if m:
            self._bump(75, f"{m.group(1)}/{m.group(2)} couches chargées sur le GPU")
        elif "load_tensors" in low or "loading model" in low:
            self._bump(40, "Chargement des poids du modèle…")
        elif "llama_model_loader" in low or "gguf" in low:
            self._bump(20, "Lecture du fichier modèle…")
        elif any(k in low for k in ("llama_context", "kv self size", "kv_self", "creating new context",
                                    "compute buffer")):
            self._bump(85, "Préparation du contexte…")
        elif "starting kobold api" in low or "please connect to custom endpoint" in low:
            self._bump(95, "Le moteur démarre son API…")

    def _failure_message(self, code: Optional[int]) -> str:
        text = "\n".join(self.log_tail).lower()
        if any(n in text for n in CORRUPT_NEEDLES):
            self.failure_kind = "corrupt"
            return f"Le moteur ne peut pas démarrer. {CORRUPT_HINT}"
        for needles, hint in ERROR_HINTS:
            if any(n in text for n in needles):
                return f"Le moteur s'est arrêté (code {code}). {hint}"
        last = " | ".join(list(self.log_tail)[-3:])
        return f"Le moteur s'est arrêté de façon inattendue (code {code}). Dernières lignes : {last}"

    def _waiter(self, proc: subprocess.Popen, gen: int) -> None:
        deadline = time.time() + int(self.cfg["load_timeout"])
        while gen == self._gen and proc.poll() is None:
            if self.client.is_alive():
                if gen == self._gen:
                    self._set(READY, "Cerveau connecté.", 100)
                return
            if time.time() > deadline:
                if gen == self._gen:
                    self._set(ERROR, "Le chargement dépasse le délai autorisé. Essaie un contexte plus "
                                     "petit ou le mode CPU, ou augmente le délai.", 0)
                    self.stop(keep_error=True)
                return
            time.sleep(0.5)

    # --- arrêt ---------------------------------------------------------
    def stop(self, keep_error: bool = False) -> None:
        self._stopping = True
        proc = self.proc
        if proc and proc.poll() is None and self.owns_process:
            try:
                if os.name == "nt":
                    # koboldcpp.exe lance un processus enfant : on tue tout l'arbre
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                                   capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
                else:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except OSError:
                    pass
            except (OSError, ProcessLookupError):
                pass
        self.proc = None
        self.owns_process = False
        if not keep_error:
            self._set(STOPPED, "Moteur arrêté.", 0)


def quarantine_engine(path: str) -> Path | None:
    """Met de côté (renomme en .corrupt, réversible) un KoboldCpp abîmé pour qu'il ne soit plus utilisé."""
    p = Path(path)
    if not p.is_file():
        return None
    dest = p.with_name(p.name + ".corrupt")
    i = 1
    while dest.exists():
        dest = p.with_name(f"{p.name}.corrupt{i}")
        i += 1
    try:
        p.rename(dest)
        return dest
    except OSError:
        return None
