"""Conversations et mémoire dans SQLite."""
import json
import sqlite3
import threading
import time
from pathlib import Path

from .paths import data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conv_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conv_id, id);
CREATE TABLE IF NOT EXISTS missions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent TEXT NOT NULL,
    title TEXT NOT NULL,
    params TEXT NOT NULL DEFAULT '{}',
    interval_s INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    next_run REAL,
    last_run REAL,
    last_status TEXT NOT NULL DEFAULT '',
    last_summary TEXT NOT NULL DEFAULT '',
    errors INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    agent TEXT NOT NULL,
    mission_id INTEGER,
    level TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    data TEXT NOT NULL DEFAULT '{}',
    read INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mission_id INTEGER,
    agent TEXT NOT NULL,
    started REAL NOT NULL,
    finished REAL NOT NULL,
    ok INTEGER NOT NULL,
    summary TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""


class Database:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else data_dir() / "fanix.db"
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            self.conn.execute("PRAGMA foreign_keys = ON")
            self.conn.executescript(SCHEMA)
            self.conn.commit()

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    # --- conversations -------------------------------------------------
    def create_conversation(self, title: str = "Nouvelle discussion") -> int:
        now = time.time()
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO conversations(title, created_at, updated_at) VALUES (?,?,?)",
                (title, now, now))
            self.conn.commit()
            return int(cur.lastrowid)

    def list_conversations(self) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT id, title, created_at, updated_at FROM conversations "
                "ORDER BY updated_at DESC, id DESC").fetchall()
        return [dict(r) for r in rows]

    def rename_conversation(self, conv_id: int, title: str) -> None:
        with self._lock:
            self.conn.execute("UPDATE conversations SET title=? WHERE id=?", (title, conv_id))
            self.conn.commit()

    def delete_conversation(self, conv_id: int) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM conversations WHERE id=?", (conv_id,))
            self.conn.commit()

    # --- messages ------------------------------------------------------
    def add_message(self, conv_id: int, role: str, content: str) -> int:
        now = time.time()
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO messages(conv_id, role, content, created_at) VALUES (?,?,?,?)",
                (conv_id, role, content, now))
            self.conn.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now, conv_id))
            self.conn.commit()
            return int(cur.lastrowid)

    def get_messages(self, conv_id: int) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT id, role, content, created_at FROM messages WHERE conv_id=? ORDER BY id",
                (conv_id,)).fetchall()
        return [dict(r) for r in rows]

    # --- mémoire (notes que FANIX doit toujours connaître) --------------
    def add_memory(self, text: str) -> int:
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO memory(text, created_at) VALUES (?,?)", (text.strip(), time.time()))
            self.conn.commit()
            return int(cur.lastrowid)

    def list_memory(self) -> list[dict]:
        with self._lock:
            rows = self.conn.execute("SELECT id, text, created_at FROM memory ORDER BY id").fetchall()
        return [dict(r) for r in rows]

    def delete_memory(self, mem_id: int) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM memory WHERE id=?", (mem_id,))
            self.conn.commit()

    # --- missions des agents -------------------------------------------
    @staticmethod
    def _mission(row) -> dict:
        d = dict(row)
        d["params"] = json.loads(d["params"] or "{}")
        d["state"] = json.loads(d["state"] or "{}")
        d["enabled"] = bool(d["enabled"])
        return d

    def add_mission(self, agent: str, title: str, params: dict, interval_s: int = 0,
                    next_run: float | None = None, enabled: bool = True) -> int:
        now = time.time()
        if next_run is None and interval_s > 0:
            next_run = now
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO missions(agent,title,params,interval_s,enabled,next_run,created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (agent, title, json.dumps(params, ensure_ascii=False), int(interval_s), int(enabled),
                 next_run, now))
            self.conn.commit()
            return int(cur.lastrowid)

    def get_mission(self, mission_id: int) -> dict | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM missions WHERE id=?", (mission_id,)).fetchone()
        return self._mission(row) if row else None

    def list_missions(self) -> list[dict]:
        with self._lock:
            rows = self.conn.execute("SELECT * FROM missions ORDER BY id").fetchall()
        return [self._mission(r) for r in rows]

    def update_mission(self, mission_id: int, **fields) -> None:
        allowed = {"title", "params", "interval_s", "enabled", "next_run", "last_run", "last_status",
                   "last_summary", "errors", "state"}
        sets, vals = [], []
        for k, v in fields.items():
            if k not in allowed:
                raise KeyError(k)
            if k in ("params", "state"):
                v = json.dumps(v, ensure_ascii=False)
            elif k == "enabled":
                v = int(bool(v))
            sets.append(f"{k}=?")
            vals.append(v)
        if not sets:
            return
        with self._lock:
            self.conn.execute(f"UPDATE missions SET {', '.join(sets)} WHERE id=?", (*vals, mission_id))
            self.conn.commit()

    def delete_mission(self, mission_id: int) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM missions WHERE id=?", (mission_id,))
            self.conn.execute("DELETE FROM runs WHERE mission_id=?", (mission_id,))
            self.conn.commit()

    def due_missions(self, now: float) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM missions WHERE enabled=1 AND next_run IS NOT NULL AND next_run<=? "
                "ORDER BY next_run", (now,)).fetchall()
        return [self._mission(r) for r in rows]

    # --- événements (surveillance) --------------------------------------
    def add_event(self, agent: str, level: str, title: str, body: str = "", mission_id: int | None = None,
                  data: dict | None = None) -> dict:
        ts = time.time()
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO events(ts,agent,mission_id,level,title,body,data) VALUES (?,?,?,?,?,?,?)",
                (ts, agent, mission_id, level, title, body, json.dumps(data or {}, ensure_ascii=False)))
            self.conn.commit()
            return {"id": int(cur.lastrowid), "ts": ts, "agent": agent, "mission_id": mission_id,
                    "level": level, "title": title, "body": body, "data": data or {}, "read": 0}

    def list_events(self, limit: int = 200, agent: str | None = None, unread_only: bool = False,
                    since: float | None = None) -> list[dict]:
        q, args = "SELECT * FROM events WHERE 1=1", []
        if agent:
            q += " AND agent=?"
            args.append(agent)
        if unread_only:
            q += " AND read=0"
        if since is not None:
            q += " AND ts>=?"
            args.append(since)
        q += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self.conn.execute(q, args).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["data"] = json.loads(d["data"] or "{}")
            out.append(d)
        return out

    def mark_events_read(self, ids: list[int] | None = None) -> None:
        with self._lock:
            if ids is None:
                self.conn.execute("UPDATE events SET read=1")
            else:
                self.conn.executemany("UPDATE events SET read=1 WHERE id=?", [(i,) for i in ids])
            self.conn.commit()

    def count_unread(self) -> int:
        with self._lock:
            return int(self.conn.execute("SELECT COUNT(*) FROM events WHERE read=0 AND level!='info'").fetchone()[0])

    # --- historique des exécutions ---------------------------------------
    def add_run(self, mission_id: int | None, agent: str, started: float, finished: float, ok: bool,
                summary: str) -> None:
        with self._lock:
            self.conn.execute("INSERT INTO runs(mission_id,agent,started,finished,ok,summary) VALUES (?,?,?,?,?,?)",
                              (mission_id, agent, started, finished, int(ok), summary[:500]))
            self.conn.commit()

    def list_runs(self, limit: int = 200) -> list[dict]:
        with self._lock:
            rows = self.conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def prune(self, max_events: int = 3000, max_runs: int = 2000) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT ?)",
                              (max_events,))
            self.conn.execute("DELETE FROM runs WHERE id NOT IN (SELECT id FROM runs ORDER BY id DESC LIMIT ?)",
                              (max_runs,))
            self.conn.commit()
