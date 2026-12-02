"""FANIX WEB WATCH : surveille des flux RSS/Atom et des pages web, signale les nouveautés et changements."""
import hashlib
import re
import zlib

from ..llmgate import LlmUnavailable
from ..netutil import HttpError, html_to_text, parse_feed
from .base import Agent, AgentResult, Context, Event, Field
from .permissions import Permission


def _h(line: str) -> str:
    return format(zlib.crc32(line.encode("utf-8")), "08x")


def _matches(text: str, keywords: list[str]) -> bool:
    low = text.lower()
    return not keywords or any(k in low for k in keywords)


class WebWatchAgent(Agent):
    id = "webwatch"
    name = "FANIX WEB WATCH"
    icon = "🌐"
    description = ("Surveille des sites et flux d'actualités (RSS/Atom) : nouveautés, pages modifiées, "
                   "changements de prix. Tu choisis les sources autorisées.")
    required_permissions = (Permission.NETWORK,)
    default_interval_s = 3600
    min_interval_s = 300
    uses_llm = True
    fields = [
        Field("sources", "Sources (une adresse par ligne)", "multiline", "", required=True,
              help="Flux RSS/Atom ou pages web. Exemple : https://www.01net.com/feed/"),
        Field("keywords", "Mots-clés (facultatif, séparés par des virgules)", "text", "",
              help="Avec des mots-clés, seules les nouveautés correspondantes déclenchent une alerte."),
        Field("price_regex", "Valeur à suivre sur une page (expression, facultatif)", "text", "",
              help=r"Exemple pour un prix : ([0-9]+[,.][0-9]{2}) ?€"),
        Field("summarize", "Résumer les nouveautés avec le cerveau (si connecté)", "bool", True),
    ]

    def validate(self, params):
        errors = super().validate(params)
        urls = [u.strip() for u in str(params.get("sources", "")).splitlines() if u.strip()]
        if len(urls) > 20:
            errors.append("20 sources au maximum par mission.")
        for u in urls:
            if not re.match(r"^https?://", u):
                errors.append(f"Adresse invalide : {u}")
        rx = str(params.get("price_regex", "")).strip()
        if rx:
            try:
                re.compile(rx)
            except re.error:
                errors.append("L'expression de valeur à suivre est invalide.")
        return errors

    def run(self, mission: dict, ctx: Context) -> AgentResult:
        p = mission["params"]
        urls = [u.strip() for u in str(p.get("sources", "")).splitlines() if u.strip()][:20]
        keywords = [k.strip().lower() for k in str(p.get("keywords", "")).split(",") if k.strip()]
        rx = re.compile(str(p["price_regex"])) if str(p.get("price_regex", "")).strip() else None
        state = mission["state"] or {}
        seen: dict = state.get("seen", {})
        pages: dict = state.get("pages", {})
        values: dict = state.get("values", {})
        events: list[Event] = []
        new_items: list[tuple[str, dict]] = []
        baseline, errors, ok_sources = 0, [], 0

        for url in urls:
            if ctx.stop.is_set():
                break
            try:
                resp = ctx.http.get(url, timeout=15)
            except HttpError as e:
                errors.append(f"{url} : {e}")
                continue
            ok_sources += 1
            feed = parse_feed(resp.body)
            if feed is not None:
                known = seen.get(url)
                ids = [it["id"] for it in feed]
                if known is None:
                    baseline += len(feed)
                else:
                    kset = set(known)
                    for it in feed:
                        if it["id"] not in kset and _matches(it["title"] + " " + it["summary"], keywords):
                            new_items.append((url, it))
                seen[url] = list(dict.fromkeys(ids + (known or [])))[:300]
                continue
            title, text = html_to_text(resp.text())
            lines = [ln for ln in text.splitlines() if len(ln) > 25][:400]
            digest = hashlib.sha1("\n".join(lines).encode("utf-8")).hexdigest()
            prev = pages.get(url)
            if prev is None:
                baseline += len(lines)
            elif prev["hash"] != digest:
                old = set(prev["lines"])
                added = [ln for ln in lines if _h(ln) not in old and _matches(ln, keywords)]
                if added:
                    events.append(Event(f"Page modifiée : {title or url}", "\n".join(a[:200] for a in added[:6])
                                        + f"\n{url}", "alerte", {"url": url}))
            pages[url] = {"hash": digest, "lines": [_h(ln) for ln in lines]}
            if rx:
                m = rx.search(text)
                if m:
                    val = m.group(1) if m.groups() else m.group(0)
                    old_val = values.get(url)
                    if old_val is not None and old_val != val:
                        events.append(Event(f"Valeur modifiée : {title or url}", f"{old_val}  →  {val}\n{url}",
                                            "alerte", {"url": url}))
                    values[url] = val

        if urls and ok_sources == 0:
            raise RuntimeError("Aucune source joignable : " + " ; ".join(errors)[:300])

        keyword_mode = bool(keywords)
        for url, it in new_items[:10]:
            body = (it["summary"] + "\n" if it["summary"] else "") + it["link"]
            events.append(Event(it["title"] or "(sans titre)", body.strip(), "alerte" if keyword_mode else "info",
                                {"url": it["link"] or url}))
        if len(new_items) > 10:
            events.append(Event(f"… et {len(new_items) - 10} autres nouveautés", "", "info"))
        if len(new_items) >= 2 and p.get("summarize", True) and ctx.llm.available():
            try:
                digest_in = "\n".join(f"- {it['title']}. {it['summary'][:150]}" for _, it in new_items[:8])
                txt = ctx.llm.ask("Tu résumes des nouveautés en français, en deux phrases maximum. "
                                  "N'invente aucune information.", digest_in, max_tokens=160, timeout=20)
                if txt:
                    events.append(Event("Résumé des nouveautés", txt, "info"))
            except LlmUnavailable:
                pass
        if baseline and not (new_items or events):
            events.append(Event("Surveillance initialisée", f"{baseline} élément(s) mémorisé(s) ; "
                                "les prochaines nouveautés seront signalées.", "info"))
        summary = f"{ok_sources}/{len(urls)} source(s) lues, {len(new_items)} nouveauté(s)"
        if errors:
            summary += f", {len(errors)} injoignable(s)"
        return AgentResult(summary, events, {"seen": seen, "pages": pages, "values": values})
