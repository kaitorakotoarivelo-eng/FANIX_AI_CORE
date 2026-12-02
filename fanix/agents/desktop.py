"""FANIX DESKTOP : actions sur le PC, toujours validées par toi : ouvrir un programme/dossier/site, ranger un dossier."""
import json
import os
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

from .base import Agent, AgentResult, Context, Event, Field
from .permissions import Permission

CATEGORIES = {
    "Images": {"jpg", "jpeg", "png", "gif", "bmp", "webp", "heic", "svg"},
    "Documents": {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "csv", "odt", "rtf", "md"},
    "Vidéos": {"mp4", "mkv", "avi", "mov", "wmv", "webm"},
    "Musique": {"mp3", "wav", "flac", "ogg", "m4a"},
    "Archives": {"zip", "rar", "7z", "tar", "gz"},
    "Programmes": {"exe", "msi", "apk"},
}
SKIP_EXT = {"part", "crdownload", "tmp", "download", "ini", "lnk", "url"}
PROGRAM_EXT = {".exe", ".lnk"}
FORBIDDEN_PARTS = ("windows", "program files", "programdata", "system32", "$recycle.bin")
ACTIONS = ("ouvrir un programme", "ouvrir un dossier", "ouvrir un site web", "ranger un dossier",
           "annuler le dernier rangement")


def default_opener(kind: str, target: str) -> None:
    if kind == "url":
        webbrowser.open(target)
    elif os.name == "nt":
        os.startfile(target)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", target])


def category_of(name: str) -> str | None:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext in SKIP_EXT:
        return None
    for cat, exts in CATEGORIES.items():
        if ext in exts:
            return cat
    return "Autres"


def check_folder_safe(folder: Path, app_dir: Path | None = None) -> str:
    """Retourne un message d'erreur si le dossier est interdit, sinon ''."""
    try:
        f = folder.resolve()
    except OSError:
        return "Dossier illisible."
    if not f.is_dir():
        return "Dossier introuvable."
    if f == Path(f.anchor) or f.parent == f:
        return "Un disque entier ne peut pas être rangé."
    low = [x.lower() for x in f.parts]
    if any(b in low for b in FORBIDDEN_PARTS):
        return "Dossier système protégé."
    if f == Path.home().resolve():
        return "Choisis un sous-dossier (Téléchargements, Bureau…), pas le dossier personnel entier."
    if app_dir and (f == app_dir.resolve() or app_dir.resolve() in f.parents):
        return "Le dossier de FANIX ne peut pas être rangé."
    return ""


def unique_path(dst: Path) -> Path:
    if not dst.exists():
        return dst
    stem, suf, i = dst.stem, dst.suffix, 1
    while True:
        cand = dst.with_name(f"{stem} ({i}){suf}")
        if not cand.exists():
            return cand
        i += 1


class DesktopAgent(Agent):
    id = "desktop"
    name = "FANIX DESKTOP"
    icon = "🖥️"
    description = ("Automatisation du PC : ouvrir un programme, un dossier ou un site ; ranger un dossier par type "
                   "de fichier (avec annulation). Chaque action te demande confirmation.")
    required_permissions = (Permission.RUN_COMMANDS, Permission.WRITE_FILES)
    schedulable = False
    fields = [
        Field("action", "Action", "choice", ACTIONS[0], choices=ACTIONS, required=True),
        Field("target", "Programme, dossier ou adresse", "path", "",
              help="Programme : un .exe ou .lnk. Dossier : chemin complet. Site : http(s)://…"),
        Field("older_than_min", "Rangement : ignorer les fichiers modifiés depuis moins de (min)", "int", 30,
              min=0, max=100000),
    ]
    opener = staticmethod(default_opener)

    def schedule_for(self, params, interval_s):
        return 0, None

    def validate(self, params):
        errors = super().validate(params)
        action, target = params.get("action"), str(params.get("target", "")).strip()
        if action != ACTIONS[4] and not target:
            errors.append("Indique le programme, le dossier ou l'adresse.")
        if action == ACTIONS[0] and target and Path(target).suffix.lower() not in PROGRAM_EXT:
            errors.append("Seuls les programmes .exe et les raccourcis .lnk sont autorisés.")
        if action == ACTIONS[2] and target and not target.lower().startswith(("http://", "https://")):
            errors.append("L'adresse doit commencer par http:// ou https://")
        return errors

    def run(self, mission: dict, ctx: Context) -> AgentResult:
        p = mission["params"]
        action, target = p.get("action"), str(p.get("target", "")).strip()
        if errs := self.validate(p):
            raise ValueError(errs[0])
        if action == ACTIONS[0]:
            path = Path(target)
            if not path.is_file():
                raise FileNotFoundError(f"Programme introuvable : {target}")
            ctx.authorize(Permission.RUN_COMMANDS, "Ouvrir un programme", str(path))
            self.opener("file", str(path))
            return AgentResult(f"Programme lancé : {path.name}", [Event(f"Programme lancé : {path.name}", str(path))])
        if action == ACTIONS[1]:
            path = Path(target)
            if not path.is_dir():
                raise FileNotFoundError(f"Dossier introuvable : {target}")
            ctx.authorize(Permission.RUN_COMMANDS, "Ouvrir un dossier", str(path))
            self.opener("file", str(path))
            return AgentResult(f"Dossier ouvert : {path.name}")
        if action == ACTIONS[2]:
            ctx.authorize(Permission.RUN_COMMANDS, "Ouvrir un site web", target)
            self.opener("url", target)
            return AgentResult("Site ouvert")
        if action == ACTIONS[3]:
            return self._organize(Path(target), int(p.get("older_than_min") or 0), ctx)
        return self._undo(ctx)

    def _plan(self, folder: Path, older_min: int) -> list[tuple[Path, Path]]:
        cutoff = time.time() - older_min * 60
        plan = []
        for f in sorted(folder.iterdir()):
            if not f.is_file() or f.name.startswith((".", "~$")) or f.name.lower() == "desktop.ini":
                continue
            cat = category_of(f.name)
            if cat is None:
                continue
            try:
                if f.stat().st_mtime > cutoff:
                    continue
            except OSError:
                continue
            plan.append((f, folder / cat / f.name))
        return plan

    def _organize(self, folder: Path, older_min: int, ctx: Context) -> AgentResult:
        if msg := check_folder_safe(folder, getattr(ctx.cfg, "app_dir", None) or _app_dir()):
            raise ValueError(msg)
        plan = self._plan(folder, older_min)
        if not plan:
            return AgentResult("Rien à ranger.", [Event("Rangement : rien à faire", str(folder))])
        counts: dict[str, int] = {}
        for _, dst in plan:
            counts[dst.parent.name] = counts.get(dst.parent.name, 0) + 1
        details = f"{folder}\n" + ", ".join(f"{c} → {n}" for c, n in counts.items()) + "\n\n" + \
                  "\n".join(f"• {s.name}" for s, _ in plan[:15]) + ("\n…" if len(plan) > 15 else "")
        ctx.authorize(Permission.WRITE_FILES, f"Ranger {len(plan)} fichier(s)", details)
        moves, failed = [], 0
        for src, dst in plan:
            try:
                dst.parent.mkdir(exist_ok=True)
                final = unique_path(dst)
                shutil.move(str(src), str(final))
                moves.append([str(src), str(final)])
            except OSError:
                failed += 1
        undo_dir = Path(ctx.data_dir) / "desktop_undo"
        undo_dir.mkdir(parents=True, exist_ok=True)
        (undo_dir / f"{time.strftime('%Y%m%d_%H%M%S')}.json").write_text(
            json.dumps({"folder": str(folder), "moves": moves}, ensure_ascii=False), encoding="utf-8")
        msg = f"{len(moves)} fichier(s) rangé(s)" + (f", {failed} ignoré(s)" if failed else "")
        return AgentResult(msg, [Event("Rangement terminé", f"{msg} dans {folder}.\nTu peux l'annuler "
                                       "(mission « annuler le dernier rangement »).", "info")])

    def _undo(self, ctx: Context) -> AgentResult:
        undo_dir = Path(ctx.data_dir) / "desktop_undo"
        files = sorted(undo_dir.glob("*.json")) if undo_dir.is_dir() else []
        if not files:
            return AgentResult("Aucun rangement à annuler.", [Event("Annulation : rien à annuler")])
        last = files[-1]
        rec = json.loads(last.read_text(encoding="utf-8"))
        ctx.authorize(Permission.WRITE_FILES, f"Annuler le rangement de {len(rec['moves'])} fichier(s)", rec["folder"])
        back = 0
        for src, dst in rec["moves"]:
            if Path(dst).exists() and not Path(src).exists():
                try:
                    shutil.move(dst, src)
                    back += 1
                except OSError:
                    pass
        last.rename(last.with_suffix(".done"))
        return AgentResult(f"{back} fichier(s) remis en place", [Event("Rangement annulé", f"{back} fichier(s) remis en place.")])


def _app_dir() -> Path:
    from ..paths import app_dir
    return app_dir()
