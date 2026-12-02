"""Fenêtre principale : écran de démarrage, chat, centre agents, zone de notification."""
import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMainWindow, QMenu, QMessageBox, QStackedWidget, QSystemTrayIcon

from .. import APP_NAME
from ..engine import ERROR, READY, STOPPED, quarantine_engine
from .chat import ChatPage
from .companion import CompanionPage
from .control import ControlCenter
from .startup import StartupPage


class EngineBridge(QObject):
    """Fait passer les événements des threads (moteur, planificateur) vers l'interface (thread Qt)."""
    state = Signal(str, str, int)
    log = Signal(str)
    event = Signal(object)
    run = Signal(object)
    approval = Signal(object)


def make_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(QColor(0, 0, 0, 0))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#19e3ff"))
    p.setPen(QColor(0, 0, 0, 0))
    p.drawEllipse(6, 6, 52, 52)
    p.setBrush(QColor("#070b13"))
    p.drawEllipse(23, 23, 18, 18)
    p.end()
    return QIcon(pm)


class MainWindow(QMainWindow):
    def __init__(self, svc, bridge: EngineBridge, start_hidden: bool = False):
        super().__init__()
        self.svc, self.bridge = svc, bridge
        self._quitting = False
        self._tray_hint_shown = False
        self._return_to = None
        self._repairs = 0
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(make_icon())
        self.resize(1180, 760)
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.startup = StartupPage(svc)
        self.chat = ChatPage(svc)
        self.control = ControlCenter(svc)
        self.companion = CompanionPage(svc)
        for w in (self.startup, self.chat, self.control, self.companion):
            self.stack.addWidget(w)

        bridge.state.connect(self._on_state)
        bridge.log.connect(self.startup.append_log)
        bridge.event.connect(self._on_event)
        bridge.approval.connect(self._on_approval)
        self.startup.start_requested.connect(self._start)
        self.startup.open_agents.connect(self.open_control)
        self.chat.engine_stop_requested.connect(self._stop)
        self.chat.open_agents.connect(self.open_control)
        self.chat.open_companion.connect(self.open_companion)
        self.startup.open_companion.connect(self.open_companion)
        self.companion.back_requested.connect(self._close_control)
        self.control.back_requested.connect(self._close_control)
        self.control.changed.connect(self._update_badge)
        svc.agents.approver = self._approve

        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._make_tray()

        if not svc.cfg["engine_path"]:
            self.startup.auto_detect_engine()
            if svc.cfg["engine_path"]:
                self.startup.set_state(STOPPED, "EN ATTENTE DU DÉMARRAGE", 0)
        if svc.cfg["api_enabled"]:
            svc.api.start()
        svc.scheduler.start()
        self._update_badge()
        if svc.cfg["auto_start_engine"] and not svc.engine.validate():
            QTimer.singleShot(800, self._start)
        if start_hidden and self.tray:
            self.hide()
        else:
            self.show()

    # --- zone de notification ----------------------------------------------------
    def _make_tray(self) -> None:
        self.tray = QSystemTrayIcon(make_icon(), self)
        self.tray.setToolTip(APP_NAME)
        menu = QMenu()
        a_open = QAction("Ouvrir FANIX", self)
        a_open.triggered.connect(self.show_window)
        a_ctl = QAction("Centre agents", self)
        a_ctl.triggered.connect(lambda: (self.show_window(), self.open_control()))
        self.a_pause = QAction("", self)
        self.a_pause.triggered.connect(self._toggle_pause)
        a_quit = QAction("Quitter FANIX", self)
        a_quit.triggered.connect(self.quit_app)
        for a in (a_open, a_ctl, self.a_pause):
            menu.addAction(a)
        menu.addSeparator()
        menu.addAction(a_quit)
        menu.aboutToShow.connect(lambda: self.a_pause.setText(
            "Reprendre les agents" if self.svc.cfg["agents_paused"] else "Mettre les agents en pause"))
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.show_window()
                                    if reason == QSystemTrayIcon.ActivationReason.DoubleClick else None)
        self.tray.show()

    def show_window(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def _toggle_pause(self) -> None:
        self.svc.cfg.update(agents_paused=not self.svc.cfg["agents_paused"])

    def quit_app(self) -> None:
        self._quitting = True
        self.close()

    # --- navigation ------------------------------------------------------------------
    def open_control(self) -> None:
        if self.stack.currentWidget() is not self.control:
            self._return_to = self.stack.currentWidget()
        self.stack.setCurrentWidget(self.control)
        self.control.refresh()

    def open_companion(self) -> None:
        if self.stack.currentWidget() is not self.companion:
            self._return_to = self.stack.currentWidget()
        self.stack.setCurrentWidget(self.companion)
        self.companion.set_engine_ready(self.svc.engine.state == READY)
        self.companion.enter()

    def _close_control(self) -> None:
        self.stack.setCurrentWidget(self._return_to or self.startup)

    # --- moteur ----------------------------------------------------------------------
    def _start(self) -> None:
        self.svc.client.set_port(int(self.svc.cfg["port"]))
        self.svc.journal.log("moteur_demarrage", modele=self.svc.cfg["model_path"], mode=self.svc.cfg["gpu_mode"])
        self.startup.apply_to_config()
        self.svc.engine.start()

    def _stop(self) -> None:
        self.chat.shutdown()
        self.svc.engine.stop()
        self.stack.setCurrentWidget(self.startup)
        self.startup.set_state(STOPPED, "Cerveau arrêté.", 0)
        self.chat.set_engine_state("stopped", "", "")

    def _on_state(self, state: str, message: str, progress: int) -> None:
        self.startup.set_state(state, message, progress)
        self.companion.set_engine_ready(state == READY)
        if state == READY:
            name = self.svc.client.model_name()
            self.chat.set_engine_state("ready", message, name)
            if self.stack.currentWidget() is not self.control:
                self.stack.setCurrentWidget(self.chat)
            else:
                self._return_to = self.chat
            self.svc.journal.log("moteur_pret", modele=name)
        elif state == ERROR:
            self.chat.set_engine_state("error", message, "")
            self.svc.journal.log("moteur_erreur", message=message)
            if self.svc.engine.failure_kind == "corrupt":
                self._offer_repair()
            elif self.stack.currentWidget() is self.chat:
                QMessageBox.warning(self, "Cerveau hors ligne", message)
                self.stack.setCurrentWidget(self.startup)
        elif state == STOPPED:
            self.chat.set_engine_state("stopped", "", "")

    def _offer_repair(self) -> None:
        self.show_window()
        self.stack.setCurrentWidget(self.startup)
        self._repairs += 1
        if self._repairs > 2:
            QMessageBox.warning(self, "Moteur toujours inutilisable",
                                "KoboldCpp ne démarre toujours pas. Ajoute le dossier de FANIX aux exclusions de ton "
                                "antivirus (Windows Defender compris), vérifie l'espace libre sur le disque, "
                                "puis relance.")
            return
        r = QMessageBox.question(self, "Réparer le moteur",
                                 "Le fichier KoboldCpp est abîmé (copie ou téléchargement incomplet) ou bloqué par "
                                 "l'antivirus.\n\nFANIX peut le mettre de côté et télécharger une copie neuve "
                                 "(environ 70 Mo), puis démarrer tout seul. Continuer ?")
        if r == QMessageBox.StandardButton.Yes:
            bad = self.svc.cfg["engine_path"]
            if bad:
                quarantine_engine(bad)
            self.svc.cfg.update(engine_path="")
            self.startup.refresh_from_config()
            self.startup.download_engine(ask=False, then_start=True)

    # --- événements des agents --------------------------------------------------------
    def _update_badge(self) -> None:
        n = self.svc.db.count_unread()
        self.chat.set_unread(n)
        if self.tray:
            self.tray.setToolTip(APP_NAME + (f" — {n} alerte(s) non lue(s)" if n else ""))

    def _on_event(self, ev: dict) -> None:
        self._update_badge()
        self.companion.on_event(ev)
        if self.tray and self.svc.cfg["notifications"] and ev["level"] in ("alerte", "erreur"):
            icon = QSystemTrayIcon.MessageIcon.Critical if ev["level"] == "erreur" \
                else QSystemTrayIcon.MessageIcon.Information
            self.tray.showMessage(ev["title"][:80], (ev["body"] or "")[:200], icon, 8000)
        self.control.refresh()

    # --- validation humaine des actions sensibles ----------------------------------------
    def _approve(self, agent_id: str, action: str, details: str) -> bool:
        if threading.current_thread() is threading.main_thread():
            return self._ask(agent_id, action, details)
        box = {"event": threading.Event(), "ok": False}
        self.bridge.approval.emit((agent_id, action, details, box))
        box["event"].wait(120)
        return bool(box["ok"])

    def _ask(self, agent_id: str, action: str, details: str) -> bool:
        self.show_window()
        r = QMessageBox.question(self, "Validation requise",
                                 f"L'agent « {agent_id} » demande l'autorisation de :\n\n{action}\n\n{details}\n\nAutoriser ?")
        return r == QMessageBox.StandardButton.Yes

    def _on_approval(self, payload) -> None:
        agent_id, action, details, box = payload
        box["ok"] = self._ask(agent_id, action, details)
        box["event"].set()

    # --- fermeture ---------------------------------------------------------------------------
    def closeEvent(self, e) -> None:
        active = any(m["enabled"] for m in self.svc.db.list_missions())
        if not self._quitting and self.tray and self.svc.cfg["tray_on_close"] and active:
            e.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self.tray.showMessage(APP_NAME, "FANIX continue en arrière-plan (agents actifs). "
                                      "Clic droit sur l'icône pour quitter.", QSystemTrayIcon.MessageIcon.Information, 6000)
            return
        self.chat.shutdown()
        self.companion.shutdown()
        self.svc.shutdown()
        if self.tray:
            self.tray.hide()
        super().closeEvent(e)
        QApplication.quit()
