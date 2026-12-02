"""FANIX RESEARCH : recherche sur le web, lit les pages et rédige une synthèse avec sources."""
import time
from pathlib import Path

from ..llmgate import LlmUnavailable
from ..websearch import gather_web_context, today_fr
from .base import Agent, AgentResult, Context, Event, Field
from .permissions import Permission

SYSTEM = ("Tu es un assistant de recherche. Réponds en français, de façon structurée et concise, "
          "uniquement à partir des sources fournies. Cite-les avec [1], [2]. Si elles ne permettent pas de "
          "répondre, dis-le franchement. N'invente rien.")


def research(question: str, ctx: Context, n_sources: int = 3) -> tuple[str, list[tuple[str, str]], bool]:
    """Retourne (texte, sources, synthèse_IA ?). Lève HttpError si le web est inaccessible."""
    web = gather_web_context(question, ctx.http, n=n_sources)
    if not web.sources:
        raise RuntimeError("Aucune source exploitable trouvée pour cette recherche.")
    listing = "\n".join(f"[{i}] {t} — {u}" for i, (t, u) in enumerate(web.sources, 1))
    try:
        answer = ctx.llm.ask(SYSTEM, f"Date du jour : {today_fr()}\nQuestion : {question}\n\nSources :\n{web.text}",
                             max_tokens=600, timeout=120)
        synth = bool(answer)
    except LlmUnavailable:
        answer, synth = "", False
    if not answer:
        answer = "(Le cerveau n'est pas connecté : voici les sources trouvées, sans synthèse.)\n\n" + \
                 "\n\n".join(web.text.split("\n\n")[:n_sources])[:1500]
    return f"{answer}\n\nSources :\n{listing}", web.sources, synth


class ResearchAgent(Agent):
    id = "research"
    name = "FANIX RESEARCH"
    icon = "🔎"
    description = "Recherche documentaire : cherche sur le web, lit les pages, compare et rédige un rapport avec sources."
    required_permissions = (Permission.NETWORK,)
    default_interval_s = 0
    min_interval_s = 3600
    uses_llm = True
    fields = [
        Field("question", "Question ou sujet à rechercher", "text", "", required=True),
        Field("sources_count", "Nombre de sources à lire", "choice", "3", choices=("2", "3", "5")),
        Field("save_report", "Enregistrer le rapport dans un fichier", "bool", True),
    ]

    def run(self, mission: dict, ctx: Context) -> AgentResult:
        p = mission["params"]
        q = str(p["question"]).strip()
        text, sources, synth = research(q, ctx, int(p.get("sources_count") or 3))
        data: dict = {"sources": [u for _, u in sources]}
        if p.get("save_report", True):
            folder = Path(ctx.data_dir) / "reports"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"recherche_{time.strftime('%Y%m%d_%H%M%S')}.md"
            path.write_text(f"# {q}\n\n{text}\n", encoding="utf-8")
            data["path"] = str(path)
        return AgentResult(f"{len(sources)} source(s)" + (", synthèse IA" if synth else ", sans synthèse"),
                           [Event(f"Recherche terminée : {q[:60]}", text, "alerte", data)])
