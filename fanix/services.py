"""Assemblage des services de l'application."""
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .agents import Agent, AgentManager, Context
from .agents.registry import all_agents
from .audit import Journal
from .client import KoboldClient
from .config import Config
from .db import Database
from .engine import EngineManager
from .llmgate import LlmGate
from .localapi import LocalAPI
from .netutil import Http
from .paths import data_dir
from .scheduler import Scheduler, make_context_factory


@dataclass
class Services:
    cfg: Config
    db: Database
    journal: Journal
    client: KoboldClient
    engine: EngineManager
    agents: AgentManager
    api: LocalAPI
    llm_lock: threading.Lock
    llm: LlmGate
    http: Http
    scheduler: Scheduler
    make_ctx: Callable[[Agent], Context]
    stop_event: threading.Event

    def shutdown(self) -> None:
        self.stop_event.set()
        self.scheduler.stop()
        self.api.stop()
        self.engine.stop()
        self.db.close()


def build_services(on_state=None, on_log=None, on_event=None, on_run=None, base_dir: Path | None = None) -> Services:
    cfg = Config()
    db = Database()
    journal = Journal()
    client = KoboldClient(port=int(cfg["port"]))
    engine = EngineManager(cfg, client, on_state=on_state, on_log=on_log)
    manager = AgentManager(journal)
    for a in all_agents():
        manager.register(a)
    api = LocalAPI(cfg, engine, client, manager, journal)
    lock = threading.Lock()
    llm = LlmGate(engine, client, lock)
    http = Http()
    stop = threading.Event()
    make_ctx = make_context_factory(cfg, db, journal, http, llm, engine, manager, base_dir or data_dir(), stop)
    scheduler = Scheduler(db, manager, cfg, journal, make_ctx, on_event=on_event, on_run=on_run)
    return Services(cfg, db, journal, client, engine, manager, api, lock, llm, http, scheduler, make_ctx, stop)
