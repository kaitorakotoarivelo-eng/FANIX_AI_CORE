"""Planificateur : exécute les missions des agents en arrière-plan, une à la fois (PC modeste)."""
import queue
import threading
import time
import traceback
from pathlib import Path
from typing import Callable, Optional

from .agents import Agent, AgentManager, AgentResult, Context, PermissionDenied


class Scheduler:
    def __init__(self, db, manager: AgentManager, cfg, journal, make_ctx: Callable[[Agent], Context],
                 on_event: Optional[Callable[[dict], None]] = None,
                 on_run: Optional[Callable[[dict], None]] = None):
        self.db, self.manager, self.cfg, self.journal = db, manager, cfg, journal
        self.make_ctx, self.on_event, self.on_run = make_ctx, on_event, on_run
        self._stop = threading.Event()
        self._manual: "queue.Queue[int]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()          # une seule exécution à la fois
        self.current: Optional[int] = None     # mission en cours
        self._runs_since_prune = 0

    # --- cycle de vie --------------------------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="fanix-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def run_now(self, mission_id: int) -> None:
        self._manual.put(mission_id)

    @property
    def paused(self) -> bool:
        return bool(self.cfg["agents_paused"])

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001  (le planificateur ne doit jamais mourir)
                self.journal.log("scheduler_erreur", detail=traceback.format_exc()[-500:])
            self._stop.wait(1.0)

    def tick(self, now: Optional[float] = None) -> int:
        """Exécute les missions manuelles demandées et celles qui sont dues. Retourne le nombre lancé."""
        n = 0
        while True:
            try:
                mid = self._manual.get_nowait()
            except queue.Empty:
                break
            self.execute(mid, forced=True)
            n += 1
        if self.paused:
            return n
        for m in self.db.due_missions(now or time.time()):
            if self._stop.is_set():
                break
            self.execute(m["id"])
            n += 1
        return n

    # --- exécution d'une mission ------------------------------------------
    def _event(self, agent: str, mission_id: Optional[int], level: str, title: str, body: str = "",
               data: Optional[dict] = None) -> None:
        ev = self.db.add_event(agent, level, title, body, mission_id, data)
        if self.on_event:
            try:
                self.on_event(ev)
            except Exception:  # noqa: BLE001
                pass

    def execute(self, mission_id: int, forced: bool = False) -> Optional[AgentResult]:
        with self._lock:
            m = self.db.get_mission(mission_id)
            if not m or (not m["enabled"] and not forced):
                return None
            agent = self.manager.get(m["agent"])
            now = time.time()
            if agent is None:
                self._event(m["agent"], mission_id, "erreur", f"Agent inconnu : {m['agent']}")
                self.db.update_mission(mission_id, enabled=False, last_status="erreur")
                return None
            missing = self.manager.missing(agent.id)
            if missing:
                if m["last_status"] != "permission":
                    self._event(agent.id, mission_id, "erreur", f"{m['title']} : autorisation manquante",
                                "Autorise : " + ", ".join(p.value for p in missing) +
                                " (Centre agents → Autorisations).")
                self.db.update_mission(mission_id, last_status="permission",
                                       next_run=None if not m["interval_s"] else now + max(m["interval_s"], 300))
                return None
            self.current = mission_id
            started = time.time()
            ctx = self.make_ctx(agent)
            m = dict(m, forced=forced)
            try:
                res = agent.run(m, ctx)
                ok, err = True, ""
            except PermissionDenied as e:
                res, ok, err = AgentResult(summary=str(e)), True, ""
                self._event(agent.id, mission_id, "info", f"{m['title']} : action non autorisée", str(e))
            except Exception as e:  # noqa: BLE001
                res, ok, err = AgentResult(), False, f"{type(e).__name__}: {e}"
                self.journal.log("agent_erreur", agent=agent.id, mission=mission_id,
                                 detail=traceback.format_exc()[-800:])
            finally:
                self.current = None
            finished = time.time()
            fields: dict = {"last_run": finished}
            if ok:
                for e in res.events:
                    self._event(agent.id, mission_id, e.level, e.title, e.body, e.data)
                fields.update(errors=0, last_status="ok", last_summary=res.summary[:300])
                if res.state is not None:
                    fields["state"] = res.state
                if res.next_run is not None:
                    fields["next_run"] = res.next_run
                elif m["interval_s"] > 0:
                    fields["next_run"] = max(finished, now) + m["interval_s"]
                else:
                    fields["next_run"] = None
                if res.disable:
                    fields.update(enabled=False, next_run=None, last_status="terminée")
            else:
                errors = m["errors"] + 1
                fields.update(errors=errors, last_status="erreur", last_summary=err[:300])
                base = max(m["interval_s"], 60)
                fields["next_run"] = (finished + min(base * 2 ** min(errors, 6), 3600)) if m["interval_s"] > 0 else None
                if errors in (1, 5) or errors % 20 == 0:
                    self._event(agent.id, mission_id, "erreur", f"{m['title']} : échec ({errors})", err)
            self.db.update_mission(mission_id, **fields)
            self.db.add_run(mission_id, agent.id, started, finished, ok, res.summary or err)
            if self.on_run:
                try:
                    self.on_run({"mission_id": mission_id, "ok": ok})
                except Exception:  # noqa: BLE001
                    pass
            self._runs_since_prune += 1
            if self._runs_since_prune >= 200:
                self._runs_since_prune = 0
                self.db.prune()
            return res if ok else None


def make_context_factory(cfg, db, journal, http, llm, engine, manager: AgentManager, data_dir: Path,
                         stop: threading.Event) -> Callable[[Agent], Context]:
    def factory(agent: Agent) -> Context:
        return Context(cfg=cfg, db=db, journal=journal, http=http, llm=llm, engine=engine, data_dir=data_dir,
                       stop=stop, authorize=lambda perm, action, details="": manager.authorize(
                           agent.id, perm, action, details))
    return factory
