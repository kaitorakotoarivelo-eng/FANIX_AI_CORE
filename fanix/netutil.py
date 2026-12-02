"""Outils réseau sûrs pour les agents : requêtes HTTP limitées, texte HTML, flux RSS/Atom."""
import ipaddress
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html.parser import HTMLParser

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) FANIX-AI-CORE/1.2"


class HttpError(Exception):
    """Erreur réseau avec message en français."""


@dataclass
class Response:
    status: int
    headers: dict
    body: bytes
    url: str

    def text(self) -> str:
        enc = "utf-8"
        m = re.search(r"charset=([\w-]+)", self.headers.get("content-type", ""), re.I)
        if m:
            enc = m.group(1)
        else:
            m2 = re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', self.body[:4096], re.I)
            if m2:
                enc = m2.group(1).decode("ascii", "ignore")
        try:
            return self.body.decode(enc, "replace")
        except LookupError:
            return self.body.decode("utf-8", "replace")


def is_private_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False  # introuvable : l'erreur sera remontée par la requête elle-même
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return True
    return False


class _Redirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, allow_private: bool):
        self.allow_private = allow_private

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not self.allow_private and is_private_host(urllib.parse.urlparse(newurl).hostname or ""):
            raise HttpError("Redirection vers une adresse locale refusée.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Http:
    def __init__(self, allow_private: bool = False):
        self.allow_private = allow_private

    def request(self, url: str, data: bytes | None = None, timeout: float = 15, max_bytes: int = 2_000_000,
                headers: dict | None = None, auth: tuple[str, str] | None = None,
                allow_private: bool | None = None) -> Response:
        allow = self.allow_private if allow_private is None else allow_private
        parts = urllib.parse.urlparse(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise HttpError("Adresse invalide : elle doit commencer par http:// ou https://")
        if not allow and is_private_host(parts.hostname):
            raise HttpError("Adresse locale refusée pour ce type de mission.")
        handlers: list = [_Redirect(allow)]
        if auth and auth[0]:
            mgr = urllib.request.HTTPPasswordMgrWithDefaultRealm()
            mgr.add_password(None, url, auth[0], auth[1])
            handlers += [urllib.request.HTTPBasicAuthHandler(mgr), urllib.request.HTTPDigestAuthHandler(mgr)]
        opener = urllib.request.build_opener(*handlers)
        hdrs = {"User-Agent": USER_AGENT, "Accept": "*/*"}
        hdrs.update(headers or {})
        req = urllib.request.Request(url, data=data, headers=hdrs)
        try:
            with opener.open(req, timeout=timeout) as r:
                body = r.read(max_bytes + 1)
                if len(body) > max_bytes:
                    body = body[:max_bytes]
                return Response(r.status, {k.lower(): v for k, v in r.headers.items()}, body, r.geturl())
        except HttpError:
            raise
        except urllib.error.HTTPError as e:
            raise HttpError(f"Le site a répondu HTTP {e.code}.") from e
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise HttpError(f"Connexion impossible ({getattr(e, 'reason', e)}).") from e

    def get(self, url: str, **kw) -> Response:
        return self.request(url, **kw)

    def post_form(self, url: str, form: dict, **kw) -> Response:
        data = urllib.parse.urlencode(form).encode()
        h = dict(kw.pop("headers", None) or {})
        h["Content-Type"] = "application/x-www-form-urlencoded"
        return self.request(url, data=data, headers=h, **kw)


# --- HTML -> texte ------------------------------------------------------
class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head", "nav", "footer", "form", "iframe"}
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "tr", "section", "article", "ul", "ol"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in self.SKIP and tag != "head":
            self.skip += 1
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in self.SKIP and tag != "head" and self.skip:
            self.skip -= 1
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(data)


def html_to_text(html: str) -> tuple[str, str]:
    """Retourne (titre, texte lisible)."""
    p = _Text()
    try:
        p.feed(html)
    except Exception:  # noqa: BLE001  (HTML cassé : on garde ce qui a été lu)
        pass
    text = "".join(p.parts)
    lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if len(ln) > 1]
    return p.title.strip(), "\n".join(lines)


# --- flux RSS / Atom ------------------------------------------------------
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_feed(data: bytes) -> list[dict] | None:
    """Retourne la liste d'éléments si `data` est un flux RSS/Atom, sinon None."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return None
    kind = _local(root.tag).lower()
    if kind not in ("rss", "feed", "rdf"):
        return None
    items = []
    for el in root.iter():
        if _local(el.tag) not in ("item", "entry"):
            continue
        d = {"id": "", "title": "", "link": "", "summary": "", "published": ""}
        for ch in el:
            n = _local(ch.tag)
            txt = (ch.text or "").strip()
            if n == "title":
                d["title"] = txt
            elif n == "link":
                d["link"] = ch.get("href") or txt
            elif n in ("guid", "id"):
                d["id"] = txt
            elif n in ("description", "summary", "content"):
                d["summary"] = html_to_text(txt)[1][:400] if "<" in txt else txt[:400]
            elif n in ("pubDate", "published", "updated", "date"):
                d["published"] = txt
        d["id"] = d["id"] or d["link"] or d["title"]
        if d["title"] or d["link"]:
            items.append(d)
    return items
