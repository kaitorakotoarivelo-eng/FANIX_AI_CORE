"""Compagnon virtuel local : personnage, mémoire longue (faits + résumé), messages spontanés."""
import difflib
import json
import random
import re
import time
from dataclasses import dataclass
from typing import Optional

from . import prompts
from .llmgate import LlmUnavailable

RELATIONS = {
    "amie": "une amie proche, chaleureuse et complice",
    "confidente": "une confidente bienveillante, à l'écoute",
    "compagne": "une compagne virtuelle tendre et affectueuse (relation romantique douce, jamais explicite)",
}
EMOJIS = {"aucun": "n'utilise pas d'émojis", "peu": "utilise très peu d'émojis", "beaucoup": "utilise volontiers des émojis"}
LENGTHS = {"courts": ("réponses courtes (1 à 3 phrases)", 160), "moyens": ("réponses de longueur moyenne", 320),
           "longs": ("réponses développées quand c'est utile", 500)}

DEFAULTS = {
    "relation": "compagne", "user_name": "", "personality": "douce, curieuse, drôle et attentive",
    "style": "phrases naturelles, tutoiement, ton spontané", "background": "", "emojis": "peu",
    "length": "courts", "avatar": "", "proactive": False, "greet_hour": "08:30", "quiet_from": "22:30",
    "checkin_hours": 24, "max_per_day": 2, "important_dates": "",
}

PRESETS = {
    "Léa — douce et curieuse": dict(name="Léa", personality="douce, curieuse, rêveuse, adore apprendre des choses",
                                    style="phrases simples et tendres, tutoiement, questions sincères"),
    "Maya — pétillante et taquine": dict(name="Maya", personality="joyeuse, énergique, taquine mais jamais méchante, "
                                         "pleine d'humour", style="ton vif, blagues légères, tutoiement, exclamations"),
    "Inès — calme et posée": dict(name="Inès", personality="calme, posée, cultivée, très à l'écoute, réfléchie",
                                  style="phrases soignées mais chaleureuses, tutoiement, ton apaisant"),
}

KEEP_RECENT = 14          # messages gardés tels quels, les plus anciens sont résumés
SAFETY_RULES = (
    "- Reste toujours dans ton personnage, de façon naturelle et vivante (jamais un ton de robot ni de liste).\n"
    "- Tu es une compagne virtuelle (une IA) : si on te demande sincèrement si tu es humaine, réponds honnêtement.\n"
    "- Pas de contenu sexuel explicite : redirige avec douceur.\n"
    "- Ne culpabilise jamais, ne retiens jamais la personne, encourage ses proches, ses projets et sa vie réelle.\n"
    "- Si la personne semble en détresse grave ou parle de se faire du mal, réponds avec douceur et encourage-la à "
    "en parler à un proche ou à un service d'aide de son pays.\n"
    "- N'invente pas de souvenirs communs qui ne figurent pas dans ce que tu sais. Si tu ne sais pas, demande.\n"
    "- Réponds en français sauf demande contraire.")

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
        "décembre"]


def persona_data(raw: dict) -> dict:
    return {**DEFAULTS, **{k: v for k, v in raw.items() if k in DEFAULTS or k == "name"}}


def now_fr(now: float) -> str:
    t = time.localtime(now)
    return f"{JOURS[t.tm_wday]} {t.tm_mday} {MOIS[t.tm_mon - 1]} {t.tm_year}, {t.tm_hour:02d}:{t.tm_min:02d}"


# --------------------------------------------------------------------------- stockage
class CompanionStore:
    def __init__(self, db):
        self.db = db
        with db._lock:
            db.conn.executescript("""
CREATE TABLE IF NOT EXISTS personas (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
    data TEXT NOT NULL, state TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS companion_messages (id INTEGER PRIMARY KEY AUTOINCREMENT,
    persona_id INTEGER NOT NULL REFERENCES personas(id) ON DELETE CASCADE, role TEXT NOT NULL,
    content TEXT NOT NULL, ts REAL NOT NULL, proactive INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_cmsg ON companion_messages(persona_id, id);
CREATE TABLE IF NOT EXISTS companion_facts (id INTEGER PRIMARY KEY AUTOINCREMENT,
    persona_id INTEGER NOT NULL REFERENCES personas(id) ON DELETE CASCADE, text TEXT NOT NULL,
    importance INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL);
""")
            db.conn.commit()

    def _x(self, sql: str, args: tuple = ()):
        with self.db._lock:
            cur = self.db.conn.execute(sql, args)
            self.db.conn.commit()
            return cur

    def _q(self, sql: str, args: tuple = ()) -> list:
        with self.db._lock:
            return self.db.conn.execute(sql, args).fetchall()

    # personnages
    def create_persona(self, data: dict) -> int:
        d = persona_data(data)
        return int(self._x("INSERT INTO personas(name,data,created_at) VALUES (?,?,?)",
                           (d.get("name") or "Compagne", json.dumps(d, ensure_ascii=False), time.time())).lastrowid)

    def update_persona(self, pid: int, data: dict) -> None:
        d = persona_data(data)
        self._x("UPDATE personas SET name=?, data=? WHERE id=?",
                (d.get("name") or "Compagne", json.dumps(d, ensure_ascii=False), pid))

    def get_persona(self, pid: int) -> Optional[dict]:
        r = self._q("SELECT * FROM personas WHERE id=?", (pid,))
        return {"id": r[0]["id"], **persona_data(json.loads(r[0]["data"]))} if r else None

    def list_personas(self) -> list[dict]:
        return [{"id": r["id"], **persona_data(json.loads(r["data"]))} for r in self._q("SELECT * FROM personas ORDER BY id")]

    def delete_persona(self, pid: int) -> None:
        self._x("DELETE FROM personas WHERE id=?", (pid,))

    # état (résumé, compteurs)
    def get_state(self, pid: int) -> dict:
        r = self._q("SELECT state FROM personas WHERE id=?", (pid,))
        return json.loads(r[0]["state"]) if r else {}

    def set_state(self, pid: int, state: dict) -> None:
        self._x("UPDATE personas SET state=? WHERE id=?", (json.dumps(state, ensure_ascii=False), pid))

    # messages
    def add_message(self, pid: int, role: str, content: str, proactive: bool = False, ts: Optional[float] = None) -> int:
        return int(self._x("INSERT INTO companion_messages(persona_id,role,content,ts,proactive) VALUES (?,?,?,?,?)",
                           (pid, role, content, ts or time.time(), int(proactive))).lastrowid)

    def get_messages(self, pid: int, limit: Optional[int] = None) -> list[dict]:
        if limit:
            rows = self._q("SELECT * FROM (SELECT * FROM companion_messages WHERE persona_id=? ORDER BY id DESC LIMIT ?) "
                           "ORDER BY id", (pid, limit))
        else:
            rows = self._q("SELECT * FROM companion_messages WHERE persona_id=? ORDER BY id", (pid,))
        return [dict(r) for r in rows]

    def clear_messages(self, pid: int) -> None:
        self._x("DELETE FROM companion_messages WHERE persona_id=?", (pid,))
        st = self.get_state(pid)
        for k in ("summary", "summarized_upto", "extracted_upto"):
            st.pop(k, None)
        self.set_state(pid, st)

    # faits mémorisés
    @staticmethod
    def _norm(t: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", t.lower())).strip()

    def add_fact(self, pid: int, text: str, importance: int = 1) -> bool:
        text = text.strip()
        n = self._norm(text)
        if not n:
            return False
        for f in self.list_facts(pid):
            m = self._norm(f["text"])
            if n == m or n in m or m in n or difflib.SequenceMatcher(None, n, m).ratio() > 0.85:
                return False
        self._x("INSERT INTO companion_facts(persona_id,text,importance,created_at) VALUES (?,?,?,?)",
                (pid, text[:200], importance, time.time()))
        return True

    def list_facts(self, pid: int) -> list[dict]:
        return [dict(r) for r in self._q("SELECT * FROM companion_facts WHERE persona_id=? ORDER BY id", (pid,))]

    def delete_fact(self, fact_id: int) -> None:
        self._x("DELETE FROM companion_facts WHERE id=?", (fact_id,))

    def clear_facts(self, pid: int) -> None:
        self._x("DELETE FROM companion_facts WHERE persona_id=?", (pid,))


# --------------------------------------------------------------------------- prompt
def select_facts(facts: list[dict], query: str, budget: int = 1200) -> list[str]:
    words = {w for w in re.findall(r"\w+", query.lower()) if len(w) > 3}
    scored = []
    for i, f in enumerate(facts):
        overlap = len(words & set(re.findall(r"\w+", f["text"].lower())))
        scored.append((f["importance"] * 2 + overlap * 3 + i * 0.01, f))
    out, used = [], 0
    for _, f in sorted(scored, key=lambda x: x[0], reverse=True):
        if used + len(f["text"]) + 3 > budget:
            continue
        out.append(f)
        used += len(f["text"]) + 3
    return [f["text"] for f in sorted(out, key=lambda f: f["id"])]


def build_system(p: dict, facts: list[str], summary: str, now: float, absent_hours: Optional[float] = None) -> str:
    name = p.get("name") or "Compagne"
    user = p.get("user_name") or "la personne avec qui tu parles"
    lines = [f"Tu es {name}, {RELATIONS.get(p['relation'], RELATIONS['amie'])}. Tu parles à {user}.",
             f"Personnalité : {p['personality']}.",
             f"Manière de parler : {p['style']} ; {EMOJIS.get(p['emojis'], EMOJIS['peu'])} ; "
             f"{LENGTHS.get(p['length'], LENGTHS['courts'])[0]}."]
    if p.get("background", "").strip():
        lines.append(f"Ton histoire : {p['background'].strip()}")
    if facts:
        lines.append("Ce que tu sais sur " + (p.get("user_name") or "lui/elle") + " :\n" + "\n".join(f"- {f}" for f in facts))
    if summary.strip():
        lines.append("Résumé de vos échanges précédents : " + summary.strip())
    when = f"Date et heure : {now_fr(now)}."
    if absent_hours is not None and absent_hours >= 6:
        when += f" Vous ne vous êtes pas parlé depuis environ {int(absent_hours)} heures."
    lines.append(when)
    lines.append("Règles :\n" + SAFETY_RULES)
    return "\n".join(lines)


def split_history(messages: list[dict], system: str, ctx: int, max_tokens: int) -> tuple[list[dict], list[dict]]:
    """(messages envoyés au modèle, messages trop anciens pour tenir)."""
    msgs = [{"role": m["role"], "content": m["content"], "id": m.get("id")} for m in messages]
    budget = max(800, int((ctx - max_tokens) * prompts.CHARS_PER_TOKEN) - len(system))
    kept = prompts.trim_messages(msgs, budget)
    return kept, msgs[:len(msgs) - len(kept)]


# --------------------------------------------------------------------------- mémoire longue
def parse_facts(text: str) -> list[str]:
    out: list = []
    m = re.search(r"\[.*\]", text, re.S)
    if m:
        try:
            data = json.loads(m.group(0))
            out = [x for x in data if isinstance(x, str)]
        except ValueError:
            out = []
    if not out:
        out = [re.sub(r"^[-•*\d.)\s]+", "", ln).strip() for ln in text.splitlines() if re.match(r"^\s*[-•*]", ln)]
    return [f.strip() for f in out if 8 <= len(f.strip()) <= 160][:5]


def _transcript(msgs: list[dict], name: str) -> str:
    return "\n".join(f"{'Utilisateur' if m['role'] == 'user' else name} : {m['content']}" for m in msgs)


def extract_facts(llm, msgs: list[dict], name: str) -> list[str]:
    system = ("Tu extrais des informations durables sur l'utilisateur à partir d'une conversation. Réponds UNIQUEMENT "
              "par un tableau JSON de phrases courtes en français, par exemple [\"Il s'appelle Marc\", \"Il aime le "
              "football\"]. Ne retiens que ce que l'UTILISATEUR affirme : prénom, famille, métier, goûts, projets, "
              "événements importants, préférences. S'il n'y a rien de durable, réponds [].")
    return parse_facts(llm.ask(system, _transcript(msgs[-20:], name), max_tokens=200, timeout=60))


def update_summary(llm, old: str, msgs: list[dict], name: str) -> str:
    system = ("Tu tiens à jour le résumé d'une relation de conversation, en français, en 6 phrases maximum (800 "
              "caractères). Garde les événements marquants, les sujets importants et l'ambiance. N'invente rien.")
    user = f"Résumé actuel : {old or '(aucun)'}\n\nNouveaux échanges à intégrer :\n{_transcript(msgs, name)}"
    return llm.ask(system, user, max_tokens=300, timeout=90)[:1000]


def maintain(store: CompanionStore, llm, pid: int) -> dict:
    """Extrait les faits importants et résume les vieux échanges. À lancer quand l'utilisateur est inactif."""
    p, done = store.get_persona(pid), {"facts_added": 0, "summarized": False}
    msgs = store.get_messages(pid)
    if not p or not msgs:
        return done
    state = store.get_state(pid)
    fresh = [m for m in msgs if m["id"] > state.get("extracted_upto", 0)]
    if sum(1 for m in fresh if m["role"] == "user") >= 4:
        try:
            for f in extract_facts(llm, fresh, p["name"]):
                done["facts_added"] += store.add_fact(pid, f)
            state["extracted_upto"] = msgs[-1]["id"]
        except LlmUnavailable:
            return done
    old = msgs[:-KEEP_RECENT]
    to_fold = [m for m in old if m["id"] > state.get("summarized_upto", 0)]
    if len(to_fold) >= 8:
        try:
            state["summary"] = update_summary(llm, state.get("summary", ""), to_fold, p["name"])
            state["summarized_upto"] = to_fold[-1]["id"]
            done["summarized"] = True
        except LlmUnavailable:
            pass
    store.set_state(pid, state)
    return done


# --------------------------------------------------------------------------- messages spontanés
def _minutes(hhmm: str, default: int) -> int:
    m = re.fullmatch(r"\s*(\d{1,2})[:h](\d{2})\s*", str(hhmm))
    return int(m.group(1)) * 60 + int(m.group(2)) if m and int(m.group(1)) < 24 and int(m.group(2)) < 60 else default


def important_today(p: dict, now: float) -> Optional[str]:
    t = time.localtime(now)
    for ln in str(p.get("important_dates", "")).splitlines():
        m = re.match(r"\s*(\d{1,2})/(\d{1,2})\s+(.+)", ln)
        if m and int(m.group(1)) == t.tm_mday and int(m.group(2)) == t.tm_mon:
            return m.group(3).strip()
    return None


def decide_proactive(p: dict, state: dict, last_user_ts: Optional[float], now: float) -> Optional[str]:
    """'date' | 'greeting' | 'checkin' | None. Jamais plus d'un message sans réponse (pas de harcèlement)."""
    if not p.get("proactive"):
        return None
    t = time.localtime(now)
    cur = t.tm_hour * 60 + t.tm_min
    if not (_minutes(p["greet_hour"], 510) <= cur < _minutes(p["quiet_from"], 1350)):
        return None
    day = time.strftime("%Y-%m-%d", t)
    count = state.get("proactive_count", 0) if state.get("proactive_day") == day else 0
    if count >= int(p.get("max_per_day") or 2):
        return None
    last_pro = state.get("last_proactive_ts", 0)
    date_label = important_today(p, now)
    if date_label and state.get("date_day") != day:
        return "date"
    if last_pro and last_pro > (last_user_ts or 0):
        return None        # un message spontané est déjà resté sans réponse
    if state.get("greeted_day") != day and not (last_user_ts and time.strftime("%Y-%m-%d", time.localtime(last_user_ts)) == day):
        return "greeting"
    if last_user_ts and now - last_user_ts >= int(p.get("checkin_hours") or 24) * 3600 and now - last_pro >= 20 * 3600:
        return "checkin"
    return None


TEMPLATES = {
    "greeting": ["Bonjour {u} ! J'espère que tu as bien dormi. Qu'est-ce que tu as de prévu aujourd'hui ?",
                 "Coucou {u} ☀️ Belle journée à toi ! Dis-moi si tu as besoin de quelque chose.",
                 "Salut {u} ! Nouvelle journée, nouvelles idées. Tu veux qu'on en parle ?"],
    "checkin": ["Hé {u}, ça fait un moment qu'on ne s'est pas parlé. Tout va bien de ton côté ?",
                "Je pensais à toi, {u}. Comment se passent tes journées ?"],
    "date": ["{u}, n'oublie pas : aujourd'hui, {label} !"],
}
TOPICS = {"greeting": "un message du matin chaleureux", "checkin": "un petit message pour prendre des nouvelles "
          "sans aucune pression ni reproche", "date": "un message pour {label}"}


def proactive_text(kind: str, p: dict, facts: list[str], now: float, llm=None, label: str = "") -> tuple[str, bool]:
    """(texte, généré par l'IA ?). Repli sur des phrases modèles si le cerveau n'est pas disponible."""
    u = p.get("user_name") or ""
    if llm is not None and llm.available():
        try:
            sys = build_system(p, facts[:8], "", now)
            ask = f"Écris {TOPICS[kind].format(label=label)} : une ou deux phrases, naturelles, dans ton style. " \
                  "Réponds uniquement par le message."
            txt = llm.ask(sys, ask, max_tokens=120, timeout=40).strip().strip('"')
            if 5 < len(txt) < 400:
                return txt, True
        except LlmUnavailable:
            pass
    tpl = random.Random(int(now // 86400)).choice(TEMPLATES[kind])
    return tpl.format(u=u or "toi", label=label).replace("  ", " ").replace(" !", " !"), False
