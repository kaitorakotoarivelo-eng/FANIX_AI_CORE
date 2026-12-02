"""Centre agents : tableau de bord, missions, surveillance (événements), historique, réglages."""
import time
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

from .. import autostart
from ..agents import PLANNED_AGENTS, SENSITIVE, Permission
from ..missions import create_mission, describe_interval, update_mission
from .theme import BAD, OK, WARN

PERM_TEXT = {
    Permission.NETWORK: "Accéder à internet / au réseau",
    Permission.READ_FILES: "Lire des fichiers que tu indiques",
    Permission.WRITE_FILES: "Déplacer ou modifier des fichiers",
    Permission.RUN_COMMANDS: "Ouvrir des programmes, dossiers ou sites",
    Permission.CAMERAS: "Accéder aux caméras que tu indiques",
    Permission.SCREEN: "Capturer l'écran",
    Permission.INPUT_CONTROL: "Contrôler clavier et souris",
}
LEVEL_ICON = {"info": "•", "alerte": "🔔", "erreur": "⚠"}
UNITS = (("secondes", 1), ("minutes", 60), ("heures", 3600), ("jours", 86400))


def fmt_ts(ts) -> str:
    return time.strftime("%d/%m %H:%M", time.localtime(ts)) if ts else "—"


class PermissionsDialog(QDialog):
    def __init__(self, svc, agent, parent=None):
        super().__init__(parent)
        self.svc, self.agent = svc, agent
        self.setWindowTitle(f"Autorisations — {agent.name}")
        self.resize(520, 300)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Cet agent ne peut faire que ce que tu autorises ici.\n"
                             "Les actions marquées ⚠ te demandent en plus une confirmation à chaque fois."))
        self.boxes = {}
        for p in agent.required_permissions or ():
            cb = QCheckBox(PERM_TEXT.get(p, p.value) + ("   ⚠ confirmation à chaque action" if p in SENSITIVE else ""))
            cb.setChecked(svc.agents.store.granted(agent.id, p))
            self.boxes[p] = cb
            lay.addWidget(cb)
        if not self.boxes:
            lay.addWidget(QLabel("Cet agent n'a besoin d'aucune autorisation particulière."))
        lay.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _save(self):
        for p, cb in self.boxes.items():
            (self.svc.agents.store.grant if cb.isChecked() else self.svc.agents.store.revoke)(self.agent.id, p)
        self.svc.journal.log("permissions_modifiees", agent=self.agent.id)
        self.accept()


class MissionDialog(QDialog):
    """Formulaire de mission généré à partir des champs de l'agent."""

    def __init__(self, svc, agent=None, mission=None, parent=None):
        super().__init__(parent)
        self.svc, self.mission = svc, mission
        self.setWindowTitle("Modifier la mission" if mission else "Nouvelle mission")
        self.resize(640, 640)
        self.widgets: dict = {}
        lay = QVBoxLayout(self)
        top = QFormLayout()
        self.agent_box = QComboBox()
        for a in svc.agents.list_agents():
            self.agent_box.addItem(f"{a.icon}  {a.name}", a.id)
        cur = (mission["agent"] if mission else (agent.id if agent else None))
        if cur:
            self.agent_box.setCurrentIndex(max(0, self.agent_box.findData(cur)))
        self.agent_box.setEnabled(mission is None)
        self.agent_box.currentIndexChanged.connect(self._build_form)
        top.addRow("Agent", self.agent_box)
        self.title = QLineEdit(mission["title"] if mission else "")
        self.title.setPlaceholderText("Nom de la mission (ex. Veille cartes graphiques)")
        top.addRow("Titre", self.title)
        lay.addLayout(top)
        self.desc = QLabel()
        self.desc.setWordWrap(True)
        self.desc.setObjectName("muted")
        lay.addWidget(self.desc)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.form_host = QWidget()
        self.form = QFormLayout(self.form_host)
        scroll.setWidget(self.form_host)
        lay.addWidget(scroll, 1)
        self.interval_row = QWidget()
        ir = QHBoxLayout(self.interval_row)
        ir.setContentsMargins(0, 0, 0, 0)
        ir.addWidget(QLabel("Répéter toutes les"))
        self.interval = QSpinBox()
        self.interval.setRange(0, 100000)
        self.unit = QComboBox()
        for n, _ in UNITS:
            self.unit.addItem(n)
        ir.addWidget(self.interval)
        ir.addWidget(self.unit)
        ir.addWidget(QLabel("(0 = lancement manuel seulement)"))
        ir.addStretch(1)
        lay.addWidget(self.interval_row)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Save).setText("Enregistrer")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Annuler")
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._build_form()

    def _agent(self):
        return self.svc.agents.get(self.agent_box.currentData())

    def _clear_form(self):
        while self.form.rowCount():
            self.form.removeRow(0)
        self.widgets = {}

    def _build_form(self):
        a = self._agent()
        self._clear_form()
        self.desc.setText(a.description)
        values = dict(a.default_params())
        if self.mission and self.mission["agent"] == a.id:
            values.update(self.mission["params"])
        for f in a.fields:
            w = self._make_widget(f, values.get(f.key, f.default))
            self.widgets[f.key] = (f, w)
            label = f.label + (" *" if f.required else "")
            self.form.addRow(label, w)
            if f.help:
                h = QLabel(f.help)
                h.setObjectName("muted")
                h.setWordWrap(True)
                self.form.addRow("", h)
        self.interval_row.setVisible(a.schedulable)
        secs = self.mission["interval_s"] if self.mission else a.default_interval_s
        unit_idx = 0
        for i, (_, mult) in enumerate(UNITS):
            if secs and secs % mult == 0:
                unit_idx = i
        self.unit.setCurrentIndex(unit_idx)
        self.interval.setValue(secs // UNITS[unit_idx][1] if secs else 0)

    def _make_widget(self, f, value):
        if f.kind == "multiline":
            w = QPlainTextEdit(str(value))
            w.setFixedHeight(90)
            return w
        if f.kind == "int":
            w = QSpinBox()
            w.setRange(f.min, min(f.max, 2_000_000_000))
            w.setValue(int(value or 0))
            return w
        if f.kind == "bool":
            w = QCheckBox()
            w.setChecked(bool(value))
            return w
        if f.kind == "choice":
            w = QComboBox()
            for c in f.choices:
                w.addItem(str(c))
            w.setCurrentText(str(value))
            return w
        if f.kind == "path":
            host = QWidget()
            h = QHBoxLayout(host)
            h.setContentsMargins(0, 0, 0, 0)
            e = QLineEdit(str(value))
            h.addWidget(e, 1)
            for label, folder in (("Fichier…", False), ("Dossier…", True)):
                b = QPushButton(label)
                b.clicked.connect(lambda _=False, e=e, folder=folder: self._browse(e, folder))
                h.addWidget(b)
            host.line = e
            return host
        return QLineEdit(str(value))

    def _browse(self, edit, folder):
        p = QFileDialog.getExistingDirectory(self, "Choisir un dossier") if folder else \
            QFileDialog.getOpenFileName(self, "Choisir un fichier")[0]
        if p:
            edit.setText(p)

    @staticmethod
    def _read(f, w):
        if f.kind == "multiline":
            return w.toPlainText().strip()
        if f.kind == "int":
            return w.value()
        if f.kind == "bool":
            return w.isChecked()
        if f.kind == "choice":
            return w.currentText()
        if f.kind == "path":
            return w.line.text().strip()
        return w.text().strip()

    def _save(self):
        a = self._agent()
        params = {k: self._read(f, w) for k, (f, w) in self.widgets.items()}
        interval = self.interval.value() * UNITS[self.unit.currentIndex()][1] if a.schedulable else 0
        title = self.title.text().strip() or f"{a.name}"
        if self.mission:
            errors = update_mission(self.svc.db, a, self.mission["id"], title, params, interval)
        else:
            mid, errors = create_mission(self.svc.db, a, title, params, interval)
        if errors:
            QMessageBox.warning(self, "Mission incomplète", "\n".join(errors))
            return
        missing = self.svc.agents.missing(a.id)
        if missing:
            r = QMessageBox.question(self, "Autorisations", "Cet agent a besoin de ton autorisation pour :\n• " +
                                     "\n• ".join(PERM_TEXT.get(p, p.value) for p in missing) + "\n\nAutoriser maintenant ?")
            if r == QMessageBox.StandardButton.Yes:
                for p in missing:
                    self.svc.agents.store.grant(a.id, p)
        self.accept()


class EventDialog(QDialog):
    def __init__(self, ev, parent=None):
        super().__init__(parent)
        self.setWindowTitle(ev["title"][:80])
        self.resize(620, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"{fmt_ts(ev['ts'])}  ·  {ev['agent']}  ·  {ev['level']}"))
        box = QPlainTextEdit(ev["body"] or "(pas de détails)")
        box.setReadOnly(True)
        lay.addWidget(box, 1)
        row = QHBoxLayout()
        path, url = ev["data"].get("path"), ev["data"].get("url")
        if path and Path(path).exists():
            b = QPushButton("Ouvrir le fichier / l'image")
            b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(path)))
            row.addWidget(b)
        if url:
            b = QPushButton("Ouvrir le lien")
            b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url)))
            row.addWidget(b)
        row.addStretch(1)
        c = QPushButton("Fermer")
        c.clicked.connect(self.accept)
        row.addWidget(c)
        lay.addLayout(row)


class ControlCenter(QWidget):
    back_requested = Signal()
    changed = Signal()

    def __init__(self, svc):
        super().__init__()
        self.svc = svc
        self.setObjectName("root")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 18)
        head = QHBoxLayout()
        back = QPushButton("←  Retour")
        back.clicked.connect(self.back_requested.emit)
        t = QLabel("CENTRE AGENTS")
        t.setObjectName("title")
        t.setStyleSheet("font-size: 22px;")
        head.addWidget(back)
        head.addWidget(t)
        head.addStretch(1)
        self.pause_btn = QPushButton()
        self.pause_btn.clicked.connect(self._toggle_pause)
        head.addWidget(self.pause_btn)
        lay.addLayout(head)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self._build_dashboard()
        self._build_missions()
        self._build_events()
        self._build_history()
        self._build_settings()
        self.tabs.currentChanged.connect(lambda _: self.refresh())
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2500)

    # --- tableau de bord ----------------------------------------------------
    def _build_dashboard(self):
        page = QWidget()
        v = QVBoxLayout(page)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        self.cards_layout = QVBoxLayout(host)
        self.cards: dict = {}
        for a in self.svc.agents.list_agents():
            card = QFrame()
            card.setObjectName("card")
            cl = QHBoxLayout(card)
            cl.setContentsMargins(16, 12, 16, 12)
            info = QVBoxLayout()
            name = QLabel(f"{a.icon}  {a.name}")
            name.setObjectName("h2")
            desc = QLabel(a.description)
            desc.setWordWrap(True)
            desc.setObjectName("muted")
            status = QLabel()
            status.setObjectName("status")
            info.addWidget(name)
            info.addWidget(desc)
            info.addWidget(status)
            cl.addLayout(info, 1)
            col = QVBoxLayout()
            b1 = QPushButton("Nouvelle mission")
            b1.clicked.connect(lambda _=False, a=a: self._new_mission(a))
            b2 = QPushButton("Autorisations")
            b2.clicked.connect(lambda _=False, a=a: self._permissions(a))
            col.addWidget(b1)
            col.addWidget(b2)
            cl.addLayout(col)
            self.cards[a.id] = status
            self.cards_layout.addWidget(card)
        soon = QLabel("Prévus plus tard (non disponibles) : " + " · ".join(n for n, _ in PLANNED_AGENTS))
        soon.setObjectName("muted")
        soon.setWordWrap(True)
        self.cards_layout.addWidget(soon)
        self.cards_layout.addStretch(1)
        scroll.setWidget(host)
        v.addWidget(scroll)
        self.tabs.addTab(page, "Agents")

    def _agent_status(self, a) -> tuple[str, str]:
        if self.svc.agents.missing(a.id):
            return "⚠ Autorisation requise", WARN
        ms = [m for m in self.svc.db.list_missions() if m["agent"] == a.id]
        cur = self.svc.scheduler.current
        if cur and any(m["id"] == cur for m in ms):
            return "⟳ En mission", OK
        if any(m["last_status"] == "erreur" and m["enabled"] for m in ms):
            return "✖ Erreur sur une mission", BAD
        active = sum(1 for m in ms if m["enabled"])
        if active:
            return f"● Actif · {active} mission(s)", OK
        return "○ Inactif", "#6f86a6"

    # --- missions -----------------------------------------------------------
    def _build_missions(self):
        page = QWidget()
        v = QVBoxLayout(page)
        row = QHBoxLayout()
        for text, fn in (("Nouvelle mission", self._new_mission), ("Modifier", self._edit),
                         ("Lancer maintenant", self._run_now), ("Activer / désactiver", self._toggle),
                         ("Supprimer", self._delete)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, fn=fn: fn())
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["État", "Mission", "Agent", "Fréquence", "Dernier passage", "Résultat"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        v.addWidget(self.table, 1)
        self.tabs.addTab(page, "Missions")

    def _selected_mission(self):
        r = self.table.currentRow()
        if r < 0:
            QMessageBox.information(self, "Missions", "Sélectionne d'abord une mission dans la liste.")
            return None
        return self.svc.db.get_mission(self.table.item(r, 1).data(Qt.ItemDataRole.UserRole))

    def _new_mission(self, agent=None):
        if MissionDialog(self.svc, agent if hasattr(agent, "id") else None, parent=self).exec():
            self.refresh()
            self.changed.emit()

    def _edit(self):
        m = self._selected_mission()
        if m and MissionDialog(self.svc, mission=m, parent=self).exec():
            self.refresh()

    def _run_now(self):
        m = self._selected_mission()
        if m:
            self.svc.scheduler.run_now(m["id"])
            QTimer.singleShot(1500, self.refresh)

    def _toggle(self):
        m = self._selected_mission()
        if m:
            on = not m["enabled"]
            fields = {"enabled": on}
            if on and m["interval_s"] > 0:
                fields["next_run"] = time.time()
            self.svc.db.update_mission(m["id"], **fields)
            self.refresh()
            self.changed.emit()

    def _delete(self):
        m = self._selected_mission()
        if m and QMessageBox.question(self, "Supprimer", f"Supprimer la mission « {m['title']} » ?") \
                == QMessageBox.StandardButton.Yes:
            self.svc.db.delete_mission(m["id"])
            self.refresh()
            self.changed.emit()

    def _permissions(self, agent):
        if PermissionsDialog(self.svc, agent, self).exec():
            self.refresh()

    # --- surveillance ---------------------------------------------------------
    def _build_events(self):
        page = QWidget()
        v = QVBoxLayout(page)
        row = QHBoxLayout()
        self.ev_agent = QComboBox()
        self.ev_agent.addItem("Tous les agents", "")
        for a in self.svc.agents.list_agents():
            self.ev_agent.addItem(a.name, a.id)
        self.ev_agent.currentIndexChanged.connect(self.refresh)
        self.ev_unread = QCheckBox("Alertes non lues seulement")
        self.ev_unread.stateChanged.connect(self.refresh)
        mark = QPushButton("Tout marquer comme lu")
        mark.clicked.connect(self._mark_all)
        row.addWidget(self.ev_agent)
        row.addWidget(self.ev_unread)
        row.addStretch(1)
        row.addWidget(mark)
        v.addLayout(row)
        self.ev_list = QListWidget()
        self.ev_list.itemDoubleClicked.connect(self._open_event)
        v.addWidget(self.ev_list, 1)
        v.addWidget(QLabel("Double-clic sur un événement pour voir les détails."))
        self.tabs.addTab(page, "Surveillance")

    def _mark_all(self):
        self.svc.db.mark_events_read()
        self.refresh()
        self.changed.emit()

    def _open_event(self, item):
        ev = item.data(Qt.ItemDataRole.UserRole)
        self.svc.db.mark_events_read([ev["id"]])
        EventDialog(ev, self).exec()
        self.refresh()
        self.changed.emit()

    # --- historique -----------------------------------------------------------
    def _build_history(self):
        page = QWidget()
        v = QVBoxLayout(page)
        self.hist = QTableWidget(0, 4)
        self.hist.setHorizontalHeaderLabels(["Date", "Agent", "Résultat", "Détail"])
        self.hist.horizontalHeader().setStretchLastSection(True)
        self.hist.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.hist.verticalHeader().setVisible(False)
        v.addWidget(self.hist)
        self.tabs.addTab(page, "Historique")

    # --- réglages ---------------------------------------------------------------
    def _build_settings(self):
        page = QWidget()
        v = QVBoxLayout(page)
        info = QLabel("Les agents travaillent en arrière-plan tant que FANIX est lancé (fenêtre ouverte ou réduite dans "
                      "la zone de notification) et que le PC est allumé. La plupart n'ont pas besoin du cerveau : "
                      "ils fonctionnent même s'il est arrêté.")
        info.setWordWrap(True)
        v.addWidget(info)
        cfg = self.svc.cfg
        self.opts = {}
        for key, text in (("notifications", "Afficher une notification Windows pour les alertes"),
                          ("tray_on_close", "Fermer la fenêtre garde FANIX actif en arrière-plan (zone de notification)"),
                          ("auto_start_engine", "Démarrer automatiquement le cerveau au lancement de FANIX")):
            cb = QCheckBox(text)
            cb.setChecked(bool(cfg[key]))
            cb.stateChanged.connect(lambda _=0, k=key, cb=cb: cfg.update(**{k: cb.isChecked()}))
            v.addWidget(cb)
            self.opts[key] = cb
        self.auto_win = QCheckBox("Lancer FANIX au démarrage de Windows (réduit dans la zone de notification)")
        self.auto_win.setChecked(autostart.is_enabled())
        self.auto_win.stateChanged.connect(self._autostart)
        v.addWidget(self.auto_win)
        v.addStretch(1)
        self.tabs.addTab(page, "Réglages")

    def _autostart(self):
        want = self.auto_win.isChecked()
        if not autostart.set_enabled(want):
            QMessageBox.warning(self, "Démarrage de Windows", "Impossible de modifier le démarrage automatique "
                                "(disponible uniquement sous Windows).")
            self.auto_win.blockSignals(True)
            self.auto_win.setChecked(not want)
            self.auto_win.blockSignals(False)

    def _toggle_pause(self):
        self.svc.cfg.update(agents_paused=not self.svc.cfg["agents_paused"])
        self.refresh()
        self.changed.emit()

    # --- rafraîchissement ------------------------------------------------------
    def refresh(self):
        if not self.isVisible():
            return
        db = self.svc.db
        paused = self.svc.cfg["agents_paused"]
        self.pause_btn.setText("▶  Reprendre les agents" if paused else "⏸  Mettre les agents en pause")
        for a in self.svc.agents.list_agents():
            text, color = self._agent_status(a)
            lbl = self.cards[a.id]
            lbl.setText(text + ("  (planificateur en pause)" if paused else ""))
            lbl.setStyleSheet(f"color: {color};")
        titles = {a.id: a.name for a in self.svc.agents.list_agents()}
        if self.tabs.currentIndex() == 1:
            sel = self.table.item(self.table.currentRow(), 1).data(Qt.ItemDataRole.UserRole) \
                if self.table.currentRow() >= 0 and self.table.item(self.table.currentRow(), 1) else None
            ms = db.list_missions()
            self.table.setRowCount(len(ms))
            for r, m in enumerate(ms):
                state = "● actif" if m["enabled"] else "○ désactivée"
                vals = [state, m["title"], titles.get(m["agent"], m["agent"]), describe_interval(m["interval_s"]),
                        fmt_ts(m["last_run"]), (m["last_status"] + " — " if m["last_status"] else "") + m["last_summary"]]
                for c, val in enumerate(vals):
                    it = QTableWidgetItem(val)
                    if c == 1:
                        it.setData(Qt.ItemDataRole.UserRole, m["id"])
                    if m["last_status"] in ("erreur", "permission"):
                        it.setForeground(QColor(BAD))
                    self.table.setItem(r, c, it)
                if m["id"] == sel:
                    self.table.selectRow(r)
        if self.tabs.currentIndex() == 2:
            self.ev_list.clear()
            for ev in db.list_events(300, self.ev_agent.currentData() or None, self.ev_unread.isChecked()):
                it = QListWidgetItem(f"{fmt_ts(ev['ts'])}   {LEVEL_ICON.get(ev['level'], '•')}  "
                                     f"[{titles.get(ev['agent'], ev['agent'])}]  {ev['title']}")
                it.setData(Qt.ItemDataRole.UserRole, ev)
                if ev["level"] == "erreur":
                    it.setForeground(QColor(BAD))
                elif ev["level"] == "alerte":
                    it.setForeground(QColor(WARN))
                else:
                    it.setForeground(QColor("#8fa3bf"))
                if not ev["read"] and ev["level"] != "info":
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self.ev_list.addItem(it)
        if self.tabs.currentIndex() == 3:
            runs = db.list_runs(200)
            self.hist.setRowCount(len(runs))
            for r, run in enumerate(runs):
                vals = [fmt_ts(run["started"]), titles.get(run["agent"], run["agent"]),
                        "OK" if run["ok"] else "Échec", run["summary"]]
                for c, val in enumerate(vals):
                    it = QTableWidgetItem(val)
                    if not run["ok"]:
                        it.setForeground(QColor(BAD))
                    self.hist.setItem(r, c, it)
