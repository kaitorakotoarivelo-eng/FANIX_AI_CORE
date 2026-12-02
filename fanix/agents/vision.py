"""FANIX VISION : détection de mouvement sur des caméras IP (image fixe HTTP), avec images enregistrées."""
import io
import time
from pathlib import Path

from ..netutil import HttpError
from .base import Agent, AgentResult, Context, Event, Field
from .permissions import Permission

W, H = 64, 48


def thumb(data: bytes):
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.load()
    return im.convert("L").resize((W, H))


def changed_percent(a, b, pixel_threshold: int = 25) -> float:
    from PIL import ImageChops
    diff = ImageChops.difference(a, b)
    n = sum(1 for v in diff.tobytes() if v > pixel_threshold)
    return 100.0 * n / (W * H)


def trigger_percent(sensitivity: int) -> float:
    """Sensibilité 1..100 -> pourcentage de l'image qui doit changer (100 = très sensible)."""
    return 0.5 + 9.5 * (100 - max(1, min(100, sensitivity))) / 100


class VisionAgent(Agent):
    id = "vision"
    name = "FANIX VISION"
    icon = "📷"
    description = ("Caméras IP : détecte les mouvements, enregistre une image de l'événement et te prévient. "
                   "Détection de changement uniquement (pas de description par IA).")
    required_permissions = (Permission.CAMERAS,)
    default_interval_s = 5
    min_interval_s = 2
    fields = [
        Field("camera_url", "Adresse de l'image de la caméra (snapshot JPEG)", "text", "", required=True,
              help="Exemple : http://192.168.1.50/snapshot.jpg — les flux RTSP ne sont pas gérés en V2."),
        Field("username", "Identifiant (facultatif)", "text", ""),
        Field("password", "Mot de passe (facultatif)", "text", ""),
        Field("sensitivity", "Sensibilité (1 à 100)", "int", 60, min=1, max=100),
        Field("cooldown_s", "Délai minimum entre deux alertes (s)", "int", 60, min=5, max=86400),
        Field("save_snapshots", "Enregistrer une image à chaque alerte", "bool", True),
    ]

    def __init__(self):
        self._prev: dict[int, object] = {}
        self._last_alert: dict[int, float] = {}

    def run(self, mission: dict, ctx: Context) -> AgentResult:
        p, st, mid = mission["params"], dict(mission["state"] or {}), mission["id"]
        events: list[Event] = []
        try:
            resp = ctx.http.get(str(p["camera_url"]), timeout=8, max_bytes=6_000_000, allow_private=True,
                                auth=(str(p.get("username", "")), str(p.get("password", ""))))
            cur = thumb(resp.body)
        except (HttpError, OSError, ValueError, ImportError) as e:
            st["fails"] = st.get("fails", 0) + 1
            if st["fails"] == 3 and not st.get("offline"):
                st["offline"] = True
                events.append(Event("Caméra injoignable", f"{p['camera_url']} : {e}", "alerte"))
            return AgentResult(f"Caméra injoignable ({st['fails']})", events, st)
        if st.get("offline"):
            events.append(Event("Caméra de nouveau joignable", "", "info"))
        st["fails"], st["offline"] = 0, False

        prev = self._prev.get(mid)
        self._prev[mid] = cur
        if prev is None:
            return AgentResult("Surveillance en cours (image de référence prise)", events, st)
        pct = changed_percent(prev, cur)
        limit = trigger_percent(int(p.get("sensitivity") or 60))
        now = time.time()
        summary = f"Mouvement {pct:.1f} % (seuil {limit:.1f} %)"
        if pct >= limit and now - self._last_alert.get(mid, 0) >= int(p.get("cooldown_s") or 60):
            self._last_alert[mid] = now
            data: dict = {}
            if p.get("save_snapshots", True):
                folder = Path(ctx.data_dir) / "vision" / str(mid)
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / (time.strftime("%Y%m%d_%H%M%S") + ".jpg")
                path.write_bytes(resp.body)
                data["path"] = str(path)
                for old in sorted(folder.glob("*.jpg"))[:-200]:   # garde les 200 dernières images
                    old.unlink(missing_ok=True)
            events.append(Event("Mouvement détecté", f"{pct:.1f} % de l'image a changé.", "alerte", data))
            summary += " — ALERTE"
        return AgentResult(summary, events, st)
