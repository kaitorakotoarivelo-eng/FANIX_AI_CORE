"""FANIX ANALYST : analyse un fichier CSV (statistiques calculées par le code, commentaire IA facultatif)."""
import csv
import hashlib
import html
import io
import statistics
import time
from collections import Counter
from pathlib import Path

from ..llmgate import LlmUnavailable
from .base import Agent, AgentResult, Context, Event, Field
from .permissions import Permission


def to_num(s: str):
    t = s.strip().replace("\u00a0", "").replace(" ", "").replace("€", "").replace("$", "").replace("%", "")
    if not t:
        return None
    if "," in t and "." in t:
        t = t.replace(",", "")
    elif "," in t:
        t = t.replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def read_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
    try:
        dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    rows = [r for r in rows if any(c.strip() for c in r)][:200_001]
    if not rows:
        raise ValueError("Le fichier est vide.")
    return [h.strip() for h in rows[0]], rows[1:]


def column_stats(values: list[str]) -> dict:
    nonempty = [v for v in values if v.strip()]
    nums = [n for n in (to_num(v) for v in nonempty) if n is not None]
    out = {"n": len(values), "empty": len(values) - len(nonempty)}
    if nonempty and len(nums) >= 0.8 * len(nonempty):
        out.update(kind="num", min=min(nums), max=max(nums), mean=statistics.fmean(nums),
                   median=statistics.median(nums), sum=sum(nums))
    else:
        out.update(kind="text", top=Counter(v.strip() for v in nonempty).most_common(5))
    return out


def fmt(x: float) -> str:
    return f"{x:,.2f}".replace(",", " ").replace(".", ",") if abs(x) < 1e15 else str(x)


def svg_bars(items: list[tuple[str, float]]) -> str:
    if not items:
        return ""
    mx = max(v for _, v in items) or 1
    h = 26 * len(items) + 10
    rows = []
    for i, (label, v) in enumerate(items):
        w = max(2, int(360 * v / mx)) if v > 0 else 2
        y = 6 + i * 26
        rows.append(f'<text x="0" y="{y + 14}" font-size="12" fill="#333">{html.escape(label[:22])}</text>'
                    f'<rect x="170" y="{y}" width="{w}" height="18" fill="#19a7c7"/>'
                    f'<text x="{176 + w}" y="{y + 14}" font-size="12" fill="#333">{html.escape(fmt(v))}</text>')
    return f'<svg width="720" height="{h}" xmlns="http://www.w3.org/2000/svg">{"".join(rows)}</svg>'


class AnalystAgent(Agent):
    id = "analyst"
    name = "FANIX ANALYST"
    icon = "📊"
    description = ("Analyse de données CSV : statistiques, regroupements, tendance, seuils d'alerte et rapport HTML. "
                   "Les chiffres sont calculés par le code, jamais inventés par l'IA.")
    required_permissions = (Permission.READ_FILES,)
    default_interval_s = 600
    min_interval_s = 30
    uses_llm = True
    fields = [
        Field("csv_path", "Fichier CSV (exporté depuis Excel si besoin)", "path", "", required=True),
        Field("column", "Colonne numérique à analyser (facultatif)", "text", ""),
        Field("group_by", "Regrouper par colonne (facultatif)", "text", ""),
        Field("threshold_above", "Alerte si une valeur dépasse (facultatif)", "text", ""),
        Field("threshold_below", "Alerte si une valeur est inférieure à (facultatif)", "text", ""),
        Field("comment", "Ajouter un commentaire du cerveau (si connecté)", "bool", True),
        Field("report", "Créer un rapport HTML", "bool", True),
    ]

    def validate(self, params):
        errors = super().validate(params)
        for k in ("threshold_above", "threshold_below"):
            v = str(params.get(k, "")).strip()
            if v and to_num(v) is None:
                errors.append("Les seuils doivent être des nombres.")
        return errors

    def run(self, mission: dict, ctx: Context) -> AgentResult:
        p, st = mission["params"], dict(mission["state"] or {})
        path = Path(str(p["csv_path"]).strip().strip('"'))
        if not path.is_file():
            raise FileNotFoundError(f"Fichier introuvable : {path}")
        sig = hashlib.sha1(path.read_bytes()).hexdigest()
        if sig == st.get("sig") and not mission.get("forced"):
            return AgentResult("Fichier inchangé", [], st)
        header, rows = read_csv(path)
        idx = {h.lower(): i for i, h in enumerate(header)}

        def col(name: str) -> int:
            if name.strip().lower() not in idx:
                raise ValueError(f"Colonne « {name} » introuvable. Colonnes : {', '.join(header)}")
            return idx[name.strip().lower()]

        cols = [[(r[i] if i < len(r) else "") for r in rows] for i in range(len(header))]
        stats = {h: column_stats(cols[i]) for i, h in enumerate(header)}
        lines = [f"Fichier : {path.name} — {len(rows)} ligne(s), {len(header)} colonne(s)"]
        for h, s in stats.items():
            if s["kind"] == "num":
                lines.append(f"• {h} : min {fmt(s['min'])}, max {fmt(s['max'])}, moyenne {fmt(s['mean'])}, "
                             f"somme {fmt(s['sum'])}" + (f", {s['empty']} vide(s)" if s["empty"] else ""))
            else:
                lines.append(f"• {h} : " + ", ".join(f"{v} ({c})" for v, c in s["top"][:3]) +
                             (f" — {s['empty']} vide(s)" if s["empty"] else ""))
        events, level = [], "info"
        groups: list[tuple[str, float]] = []
        if str(p.get("column", "")).strip():
            ci = col(p["column"])
            vals = [to_num(v) for v in cols[ci]]
            nums = [v for v in vals if v is not None]
            if len(nums) >= 4:
                half = len(nums) // 2
                a, b = statistics.fmean(nums[:half]), statistics.fmean(nums[half:])
                if a:
                    lines.append(f"Tendance de « {header[ci]} » : {(b - a) / abs(a) * 100:+.1f} % entre la 1re et la 2e moitié")
            for key, cmp, word in (("threshold_above", lambda v, t: v > t, "dépasse"),
                                   ("threshold_below", lambda v, t: v < t, "est inférieure à")):
                if str(p.get(key, "")).strip():
                    t = to_num(str(p[key]))
                    hit = [v for v in nums if cmp(v, t)]
                    if hit:
                        level = "alerte"
                        ext = max(hit) if key == "threshold_above" else min(hit)
                        events.append(Event(f"Seuil franchi : {header[ci]}",
                                            f"{len(hit)} valeur(s) {word} {fmt(t)} (extrême : {fmt(ext)}).", "alerte"))
            if str(p.get("group_by", "")).strip():
                gi, acc = col(p["group_by"]), {}
                for g, v in zip(cols[gi], vals):
                    if v is not None:
                        acc[g.strip() or "(vide)"] = acc.get(g.strip() or "(vide)", 0.0) + v
                groups = sorted(acc.items(), key=lambda kv: kv[1], reverse=True)[:10]
                lines.append(f"Somme de « {header[ci]} » par « {header[gi]} » : " +
                             ", ".join(f"{k} {fmt(v)}" for k, v in groups[:5]))
        elif str(p.get("group_by", "")).strip():
            gi = col(p["group_by"])
            groups = [(k, float(c)) for k, c in Counter(g.strip() or "(vide)" for g in cols[gi]).most_common(10)]
            lines.append(f"Répartition par « {header[gi]} » : " + ", ".join(f"{k} ({int(v)})" for k, v in groups[:5]))
        text = "\n".join(lines)
        data: dict = {}
        if p.get("comment", True) and ctx.llm.available():
            try:
                c = ctx.llm.ask("Tu commentes des statistiques en français, en trois phrases maximum. "
                                "Appuie-toi uniquement sur ces chiffres, n'invente rien.", text[:3000],
                                max_tokens=220, timeout=30)
                if c:
                    text += f"\n\nCommentaire IA : {c}"
            except LlmUnavailable:
                pass
        if p.get("report", True):
            folder = Path(ctx.data_dir) / "reports"
            folder.mkdir(parents=True, exist_ok=True)
            rp = folder / f"analyse_{path.stem}_{time.strftime('%Y%m%d_%H%M%S')}.html"
            rp.write_text(
                "<!doctype html><meta charset='utf-8'><title>Analyse</title>"
                "<body style='font-family:Segoe UI,Arial;max-width:800px;margin:30px auto'>"
                f"<h1>Analyse de {html.escape(path.name)}</h1><pre style='white-space:pre-wrap'>{html.escape(text)}</pre>"
                f"{svg_bars(groups)}</body>", encoding="utf-8")
            data["path"] = str(rp)
        st["sig"] = sig
        events.insert(0, Event(f"Analyse : {path.name}", text, level if level == "alerte" else "info", data))
        return AgentResult(f"{len(rows)} lignes analysées", events, st)
