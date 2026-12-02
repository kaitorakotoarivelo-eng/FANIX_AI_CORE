"""Recherche web pour FANIX : DuckDuckGo (page HTML) puis Wikipédia en secours, et lecture des pages."""
import datetime
import json
import re
import urllib.parse
from dataclasses import dataclass, field
from html.parser import HTMLParser

from .netutil import Http, HttpError, html_to_text


@dataclass
class Hit:
    title: str
    url: str
    snippet: str = ""
    text: str = ""


@dataclass
class WebContext:
    text: str = ""
    sources: list[tuple[str, str]] = field(default_factory=list)


_FRESH = re.compile(
    r"\b(derni[eè]re?s?|actualit[ée]s?|actu|aujourd'?hui|en ce moment|maintenant|cette semaine|ce mois|"
    r"r[ée]cent(?:e|s|es)?|nouveaut[ée]s?|nouveau|nouvelles?|breaking|news|prix|co[uû]t|tarifs?|"
    r"cours (?:du|de|d')|m[ée]t[ée]o|score|r[ée]sultats?|classement|pr[ée]sident|premier ministre|"
    r"date de sortie|sorti|disponible|en vente|promo|202[4-9])\b", re.I)


def needs_web(text: str) -> bool:
    """Vrai si la question porte probablement sur une information récente ou chiffrée."""
    return bool(_FRESH.search(text)) and len(text.strip()) > 8


def clean_query(text: str) -> str:
    q = re.sub(r"\s+", " ", text.strip())
    return q[:200]


class _DDG(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hits: list[Hit] = []
        self._mode = ""
        self._buf: list[str] = []
        self._href = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag == "a" and "result__a" in cls:
            self._mode, self._buf, self._href = "title", [], a.get("href") or ""
        elif tag in ("a", "td", "div") and ("result__snippet" in cls or "result-snippet" in cls):
            self._mode, self._buf = "snippet", []

    def handle_data(self, data):
        if self._mode:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if not self._mode:
            return
        if self._mode == "title" and tag == "a":
            url = _real_url(self._href)
            title = re.sub(r"\s+", " ", "".join(self._buf)).strip()
            if url and title:
                self.hits.append(Hit(title, url))
            self._mode = ""
        elif self._mode == "snippet" and tag in ("a", "td", "div"):
            if self.hits and not self.hits[-1].snippet:
                self.hits[-1].snippet = re.sub(r"\s+", " ", "".join(self._buf)).strip()
            self._mode = ""


def _real_url(href: str) -> str:
    if href.startswith("//"):
        href = "https:" + href
    p = urllib.parse.urlparse(href)
    if "duckduckgo.com" in p.netloc and p.path.startswith("/l/"):
        q = urllib.parse.parse_qs(p.query).get("uddg")
        return q[0] if q else ""
    return href if p.scheme in ("http", "https") and "duckduckgo.com" not in p.netloc else ""


def parse_ddg(html: str) -> list[Hit]:
    p = _DDG()
    p.feed(html)
    seen, out = set(), []
    for h in p.hits:
        if h.url not in seen:
            seen.add(h.url)
            out.append(h)
    return out


def search_ddg(query: str, http: Http, n: int) -> list[Hit]:
    r = http.post_form("https://html.duckduckgo.com/html/", {"q": query, "kl": "fr-fr"}, timeout=15)
    return parse_ddg(r.text())[:n]


def search_wikipedia(query: str, http: Http, n: int) -> list[Hit]:
    base = "https://fr.wikipedia.org/w/api.php?"
    r = http.get(base + urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": query,
                                                 "format": "json", "srlimit": n, "utf8": 1}))
    items = json.loads(r.text()).get("query", {}).get("search", [])
    if not items:
        return []
    titles = "|".join(i["title"] for i in items)
    r2 = http.get(base + urllib.parse.urlencode({"action": "query", "prop": "extracts", "exintro": 1,
                                                  "explaintext": 1, "exlimit": n, "titles": titles,
                                                  "format": "json", "utf8": 1}))
    extracts = {p["title"]: p.get("extract", "") for p in json.loads(r2.text()).get("query", {}).get("pages", {}).values()}
    hits = []
    for i in items:
        url = "https://fr.wikipedia.org/wiki/" + urllib.parse.quote(i["title"].replace(" ", "_"))
        snippet = re.sub(r"<[^>]+>", "", i.get("snippet", ""))
        hits.append(Hit(i["title"] + " (Wikipédia)", url, snippet, extracts.get(i["title"], "")))
    return hits


def search(query: str, http: Http, n: int = 5) -> list[Hit]:
    errors = []
    for backend in (search_ddg, search_wikipedia):
        try:
            hits = backend(query, http, n)
            if hits:
                return hits
        except (HttpError, ValueError, KeyError) as e:
            errors.append(str(e))
    if errors:
        raise HttpError("Recherche web indisponible : " + " / ".join(errors))
    return []


def fetch_page_text(url: str, http: Http, max_chars: int = 1800) -> str:
    r = http.get(url, timeout=12, max_bytes=1_500_000)
    ctype = r.headers.get("content-type", "")
    if "html" not in ctype and "text" not in ctype and "xml" not in ctype:
        return ""
    _, text = html_to_text(r.text())
    return text[:max_chars]


def gather_web_context(query: str, http: Http, n: int = 3, per_page: int = 1800) -> WebContext:
    ctx = WebContext()
    parts = []
    for hit in search(clean_query(query), http, n + 2):
        if len(ctx.sources) >= n:
            break
        text = hit.text[:per_page]
        if len(text) < 200:
            try:
                text = fetch_page_text(hit.url, http, per_page)
            except HttpError:
                text = ""
        text = text if len(text) >= 120 else hit.snippet
        if len(text) < 40:
            continue
        ctx.sources.append((hit.title, hit.url))
        parts.append(f"[{len(ctx.sources)}] {hit.title}\n{text}")
    ctx.text = "\n\n".join(parts)
    return ctx


def today_fr() -> str:
    d = datetime.date.today()
    mois = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
            "novembre", "décembre"]
    return f"{d.day} {mois[d.month - 1]} {d.year}"


WEB_SYSTEM_NOTE = (
    "\n\nSources web trouvées à l'instant (date du jour : {date}). Appuie-toi UNIQUEMENT sur elles pour les faits "
    "récents, cite-les avec [1], [2]… et dis clairement si elles ne suffisent pas.\n\n{context}")
NO_WEB_NOTE = (
    "\n\nDate du jour : {date}. Tu n'as pas accès à internet dans cette discussion : pour les actualités, prix, "
    "scores ou événements récents, dis que tu ne peux pas le vérifier au lieu d'inventer.")
