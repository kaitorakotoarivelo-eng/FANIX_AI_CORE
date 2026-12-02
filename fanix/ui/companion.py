"""Page Compagnon : discussion avec un personnage virtuel local, mémoire longue, réglages du personnage."""
import time
from pathlib import Path

from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
                               QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from .. import companion as C
from ..missions import sync_companion_mission
from ..think import split_think
from .chat import Bubble, ChatInput, GenerateWorker
from .theme import OK


def avatar_pixmap(path: str, name: str, size: int = 56) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(QColor(0, 0, 0, 0))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    clip.addEllipse(0, 0, size, size)
    p.setClipPath(clip)
    src = QPixmap(path) if path and Path(path).is_file() else QPixmap()
    if not src.isNull():
        src = src.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                         Qt.TransformationMode.SmoothTransformation)
        p.drawPixmap((size - src.width()) // 2, (size - src.height()) // 2, src)
    else:
        p.fillRect(0, 0, size, size, QColor("#12405a"))
        p.setPen(QColor("#e8fbff"))
        f = p.font()
        f.setPointSize(int(size * 0.32))
        f.setBold(True)
        p.setFont(f)
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, (name[:1] or "?").upper())
    p.end()
    return pm


class MaintainWorker(QThread):
    """Extrait les faits importants / résume les vieux échanges, en tâche de fond."""

    def __init__(self, svc, pid):
        super().__init__()
        self.svc, self.pid = svc, pid

    def run(self):
        try:
            C.maintain(C.CompanionStore(self.svc.db), self.svc.llm, self.pid)
        except Exception as e:  # noqa: BLE001
            self.svc.journal.log("compagnon_memoire_erreur", detail=str(e)[:200])


class PersonaDialog(QDialog):
    def __init__(self, store, persona=None, parent=None):
        super().__init__(parent)
        self.store, self.persona = store, persona
        self.deleted = False
        self.setWindowTitle("Modifier le personnage" if persona else "Nouveau personnage")
        self.resize(640, 720)
        p = C.persona_data(persona or {})
        p["name"] = (persona or {}).get("name", "")
        lay = QVBoxLayout(self)
        if not persona:
            row = QHBoxLayout()
            row.addWidget(QLabel("Partir d'un modèle :"))
            self.preset = QComboBox()
            self.preset.addItem("— personnalisé —")
            for k in C.PRESETS:
                self.preset.addItem(k)
            self.preset.currentTextChanged.connect(self._apply_preset)
            row.addWidget(self.preset, 1)
            lay.addLayout(row)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        f = QFormLayout(host)
        scroll.setWidget(host)
        lay.addWidget(scroll, 1)
        self.name = QLineEdit(p["name"])
        f.addRow("Prénom du personnage", self.name)
        self.user_name = QLineEdit(p["user_name"])
        self.user_name.setPlaceholderText("Comment doit-elle t'appeler ?")
        f.addRow("Ton prénom / surnom", self.user_name)
        self.relation = QComboBox()
        for k in C.RELATIONS:
            self.relation.addItem(k, k)
        self.relation.setCurrentIndex(max(0, self.relation.findData(p["relation"])))
        f.addRow("Relation", self.relation)
        self.personality = QPlainTextEdit(p["personality"])
        self.personality.setFixedHeight(64)
        f.addRow("Personnalité", self.personality)
        self.style = QLineEdit(p["style"])
        f.addRow("Manière de parler", self.style)
        self.background = QPlainTextEdit(p["background"])
        self.background.setFixedHeight(80)
        self.background.setPlaceholderText("Son histoire, ses passions, son métier… (facultatif)")
        f.addRow("Histoire", self.background)
        self.emojis = QComboBox()
        for k in C.EMOJIS:
            self.emojis.addItem(k, k)
        self.emojis.setCurrentIndex(max(0, self.emojis.findData(p["emojis"])))
        f.addRow("Émojis", self.emojis)
        self.length = QComboBox()
        for k in C.LENGTHS:
            self.length.addItem(k, k)
        self.length.setCurrentIndex(max(0, self.length.findData(p["length"])))
        f.addRow("Longueur des réponses", self.length)
        ar = QWidget()
        h = QHBoxLayout(ar)
        h.setContentsMargins(0, 0, 0, 0)
        self.avatar = QLineEdit(p["avatar"])
        b = QPushButton("Choisir une image…")
        b.clicked.connect(self._pick_avatar)
        h.addWidget(self.avatar, 1)
        h.addWidget(b)
        f.addRow("Photo / avatar", ar)
        self.proactive = QCheckBox("Elle m'écrit spontanément (bonjour, nouvelles, dates importantes)")
        self.proactive.setChecked(bool(p["proactive"]))
        f.addRow("", self.proactive)
        self.greet = QLineEdit(p["greet_hour"])
        f.addRow("Pas de message avant (HH:MM)", self.greet)
        self.quiet = QLineEdit(p["quiet_from"])
        f.addRow("Pas de message après (HH:MM)", self.quiet)
        self.checkin = QSpinBox()
        self.checkin.setRange(2, 720)
        self.checkin.setValue(int(p["checkin_hours"]))
        f.addRow("Prend des nouvelles après (heures)", self.checkin)
        self.maxday = QSpinBox()
        self.maxday.setRange(1, 6)
        self.maxday.setValue(int(p["max_per_day"]))
        f.addRow("Messages spontanés max par jour", self.maxday)
        self.dates = QPlainTextEdit(p["important_dates"])
        self.dates.setFixedHeight(64)
        self.dates.setPlaceholderText("Une par ligne : 14/02 Anniversaire de Sarah")
        f.addRow("Dates importantes", self.dates)
        note = QLabel("Elle ne t'écrit jamais deux fois de suite sans que tu aies répondu.")
        note.setObjectName("muted")
        lay.addWidget(note)
        row = QHBoxLayout()
        if persona:
            d = QPushButton("Supprimer ce personnage")
            d.setObjectName("danger")
            d.clicked.connect(self._delete)
            row.addWidget(d)
        row.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Save).setText("Enregistrer")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Annuler")
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        row.addWidget(bb)
        lay.addLayout(row)

    def _apply_preset(self, key: str) -> None:
        pr = C.PRESETS.get(key)
        if pr:
            self.name.setText(pr["name"])
            self.personality.setPlainText(pr["personality"])
            self.style.setText(pr["style"])

    def _pick_avatar(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Choisir une image", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if p:
            self.avatar.setText(p)

    def _delete(self) -> None:
        if QMessageBox.question(self, "Supprimer", "Supprimer ce personnage, ses conversations et ses souvenirs ?") \
                == QMessageBox.StandardButton.Yes:
            self.store.delete_persona(self.persona["id"])
            self.deleted = True
            self.accept()

    def _save(self) -> None:
        if not self.name.text().strip():
            QMessageBox.warning(self, "Personnage", "Donne un prénom au personnage.")
            return
        data = dict(name=self.name.text().strip(), user_name=self.user_name.text().strip(),
                    relation=self.relation.currentData(), personality=self.personality.toPlainText().strip(),
                    style=self.style.text().strip(), background=self.background.toPlainText().strip(),
                    emojis=self.emojis.currentData(), length=self.length.currentData(), avatar=self.avatar.text().strip(),
                    proactive=self.proactive.isChecked(), greet_hour=self.greet.text().strip() or "08:30",
                    quiet_from=self.quiet.text().strip() or "22:30", checkin_hours=self.checkin.value(),
                    max_per_day=self.maxday.value(), important_dates=self.dates.toPlainText().strip())
        if self.persona:
            self.store.update_persona(self.persona["id"], data)
            self.saved_id = self.persona["id"]
        else:
            self.saved_id = self.store.create_persona(data)
        self.accept()


class FactsDialog(QDialog):
    def __init__(self, store, persona, parent=None):
        super().__init__(parent)
        self.store, self.pid = store, persona["id"]
        self.setWindowTitle(f"Ce que {persona['name']} sait de toi")
        self.resize(600, 560)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Souvenirs retenus automatiquement pendant vos discussions. Tu peux en ajouter, "
                             "corriger (supprimer puis ajouter) ou tout effacer."))
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Ajouter un souvenir : « Il adore la pizza »")
        self.edit.returnPressed.connect(self._add)
        row.addWidget(self.edit, 1)
        for text, fn in (("Ajouter", self._add), ("Supprimer", self._delete), ("Tout oublier", self._clear)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, fn=fn: fn())
            row.addWidget(b)
        lay.addLayout(row)
        lay.addWidget(QLabel("Résumé des échanges anciens (généré automatiquement) :"))
        self.summary = QPlainTextEdit(store.get_state(self.pid).get("summary", "") or "(pas encore de résumé)")
        self.summary.setReadOnly(True)
        self.summary.setFixedHeight(90)
        lay.addWidget(self.summary)
        self._reload()

    def _reload(self) -> None:
        self.list.clear()
        for f in self.store.list_facts(self.pid):
            it = QListWidgetItem(f["text"])
            it.setData(Qt.ItemDataRole.UserRole, f["id"])
            self.list.addItem(it)

    def _add(self) -> None:
        if self.edit.text().strip():
            self.store.add_fact(self.pid, self.edit.text(), importance=2)
            self.edit.clear()
            self._reload()

    def _delete(self) -> None:
        it = self.list.currentItem()
        if it:
            self.store.delete_fact(it.data(Qt.ItemDataRole.UserRole))
            self._reload()

    def _clear(self) -> None:
        if QMessageBox.question(self, "Tout oublier", "Effacer tous les souvenirs ?") == QMessageBox.StandardButton.Yes:
            self.store.clear_facts(self.pid)
            self._reload()


class CompanionPage(QWidget):
    back_requested = Signal()

    def __init__(self, svc):
        super().__init__()
        self.svc = svc
        self.store = C.CompanionStore(svc.db)
        self.pid = None
        self.persona = None
        self.worker = None
        self.maint = None
        self.bubble = None
        self.buffer = ""
        self._ready = False
        self.setObjectName("root")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        top = QWidget()
        top.setObjectName("topbar")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(20, 10, 20, 10)
        back = QPushButton("←  Retour")
        back.clicked.connect(self.back_requested.emit)
        tl.addWidget(back)
        self.avatar = QLabel()
        tl.addWidget(self.avatar)
        info = QVBoxLayout()
        self.who = QComboBox()
        self.who.currentIndexChanged.connect(self._persona_changed)
        self.status = QLabel()
        self.status.setObjectName("status")
        info.addWidget(self.who)
        info.addWidget(self.status)
        tl.addLayout(info)
        tl.addStretch(1)
        for text, fn in (("Personnage", self._edit), ("Nouveau", self._new), ("Souvenirs", self._facts),
                         ("Effacer la discussion", self._clear)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, fn=fn: fn())
            tl.addWidget(b)
        lay.addWidget(top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        host = QWidget()
        self.msgs = QVBoxLayout(host)
        self.msgs.setContentsMargins(24, 18, 24, 18)
        self.msgs.setSpacing(12)
        self.msgs.addStretch(1)
        self.scroll.setWidget(host)
        lay.addWidget(self.scroll, 1)

        bottom = QWidget()
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(24, 10, 24, 18)
        self.input = ChatInput()
        self.input.setFixedHeight(64)
        self.input.submitted.connect(self.send_or_stop)
        bl.addWidget(self.input, 1)
        self.btn = QPushButton("Envoyer")
        self.btn.setObjectName("send")
        self.btn.clicked.connect(self.send_or_stop)
        bl.addWidget(self.btn, alignment=Qt.AlignmentFlag.AlignBottom)
        lay.addWidget(bottom)

        self.timer = QTimer(self)               # entretien de la mémoire après 20 s d'inactivité
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._maintain)

    # --- entrée dans la page ----------------------------------------------------
    def enter(self) -> None:
        self._fill_personas(self.pid)
        if not self.store.list_personas():
            self._new(first=True)

    def set_engine_ready(self, ready: bool) -> None:
        self._ready = ready
        self._update_status()

    def _update_status(self) -> None:
        if self.persona:
            self.status.setText("● en ligne" if self._ready else "○ cerveau éteint : démarre-le pour lui parler")
            self.status.setStyleSheet(f"color: {OK if self._ready else '#6f86a6'};")
        self.btn.setEnabled(self.worker is not None or self._ready)

    def _fill_personas(self, select=None) -> None:
        self.who.blockSignals(True)
        self.who.clear()
        for p in self.store.list_personas():
            self.who.addItem(p["name"], p["id"])
        idx = self.who.findData(select) if select else 0
        self.who.setCurrentIndex(max(0, idx))
        self.who.blockSignals(False)
        self._persona_changed()

    def _persona_changed(self) -> None:
        pid = self.who.currentData()
        self.pid = pid
        self.persona = self.store.get_persona(pid) if pid else None
        if self.persona:
            self.avatar.setPixmap(avatar_pixmap(self.persona["avatar"], self.persona["name"]))
            self.input.setPlaceholderText(f"Écris à {self.persona['name']}…")
        self._load()
        self._update_status()

    # --- affichage ---------------------------------------------------------------
    def _clear_view(self) -> None:
        while self.msgs.count() > 1:
            item = self.msgs.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _add(self, role: str, text: str) -> Bubble:
        who = self.persona["name"].upper() if (self.persona and role == "assistant") else None
        b = Bubble(role, text, who)
        row = QHBoxLayout()
        if role == "user":
            row.addSpacing(90)
            row.addWidget(b, 1)
        else:
            row.addWidget(b, 1)
            row.addSpacing(90)
        holder = QWidget()
        row.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(row)
        self.msgs.insertWidget(self.msgs.count() - 1, holder)
        self._bottom()
        return b

    def _bottom(self) -> None:
        QTimer.singleShot(20, lambda: self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum()))

    def _load(self) -> None:
        if self.worker:
            return
        self._clear_view()
        if not self.pid:
            return
        msgs = self.store.get_messages(self.pid, 80)
        if not msgs:
            hello = QLabel(f"Dis bonjour à {self.persona['name']} 🙂")
            hello.setObjectName("muted")
            hello.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.msgs.insertWidget(0, hello)
        for m in msgs:
            self._add(m["role"], m["content"])

    def on_event(self, ev: dict) -> None:
        """Un message spontané vient d'arriver : l'afficher si on est sur la page."""
        if ev.get("agent") == "companion" and self.isVisible() and not self.worker:
            self._load()

    # --- envoi -------------------------------------------------------------------------
    def send_or_stop(self) -> None:
        if self.worker:
            self.worker.stop()
            return
        text = self.input.toPlainText().strip()
        if not text or not self._ready or not self.persona:
            return
        p, pid, now = self.persona, self.pid, time.time()
        prev = [m for m in self.store.get_messages(pid, 200) if m["role"] == "user"]
        absent = (now - prev[-1]["ts"]) / 3600 if prev else None
        if not self.store.get_messages(pid, 1):
            self._clear_view()          # retire le message d'accueil
        self.store.add_message(pid, "user", text)
        self.input.clear()
        self._add("user", text)
        state = self.store.get_state(pid)
        facts = C.select_facts(self.store.list_facts(pid), text)
        system = C.build_system(p, facts, state.get("summary", ""), now, absent)
        tpl, no_think, params = self.svc.engine.gen_settings()
        params = dict(params, max_tokens=C.LENGTHS[p["length"]][1], temperature=0.85)
        history, _ = C.split_history(self.store.get_messages(pid), system, int(params["context_size"]),
                                     int(params["max_tokens"]))
        self.buffer = ""
        self.bubble = self._add("assistant", "…")
        self.worker = GenerateWorker(self.svc, tpl, system, history, params, no_think, None, notes=False)
        self.worker.chunk.connect(self._chunk)
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.status.connect(lambda m: self.bubble and not self.buffer and self.bubble.set_text(m or "…", False))
        self.worker.finished.connect(self._finished)
        self.btn.setText("Arrêter")
        self.btn.setEnabled(True)
        self.timer.stop()
        self.worker.start()

    def _visible(self, raw: str) -> str:
        return raw if self.svc.cfg["think_mode"] == "show" else split_think(raw)[0]

    def _chunk(self, piece: str) -> None:
        self.buffer += piece
        if self.bubble:
            bar = self.scroll.verticalScrollBar()
            near = bar.value() >= bar.maximum() - 80
            self.bubble.set_text(self._visible(self.buffer) or "…", final=False)
            if near:
                self._bottom()

    def _done(self) -> None:
        text = self._visible(self.buffer).strip()
        if self.bubble and text:
            self.bubble.set_text(text, final=True)
            self.store.add_message(self.pid, "assistant", text)
        elif self.bubble:
            self.bubble.set_text("(pas de réponse)", final=False)

    def _failed(self, msg: str) -> None:
        partial = self._visible(self.buffer).strip()
        if self.bubble:
            if partial:
                self.bubble.set_text(partial, final=True)
                self.store.add_message(self.pid, "assistant", partial)
            else:
                self.bubble.parentWidget().deleteLater()
        self._add("error", msg)

    def _finished(self) -> None:
        self.worker.deleteLater()
        self.worker = None
        self.bubble = None
        self.btn.setText("Envoyer")
        self._update_status()
        self.timer.start(20000)
        self.input.setFocus()

    def _maintain(self) -> None:
        if self.worker or not self.pid or not self._ready or (self.maint and self.maint.isRunning()):
            return
        self.maint = MaintainWorker(self.svc, self.pid)
        self.maint.start()

    def shutdown(self) -> None:
        if self.worker:
            self.worker.stop()
            self.worker.wait(3000)

    # --- gestion du personnage -------------------------------------------------------------
    def _sync_mission(self) -> None:
        wanted = any(p["proactive"] for p in self.store.list_personas())
        sync_companion_mission(self.svc.db, self.svc.agents.get("companion"), wanted)

    def _new(self, first: bool = False) -> None:
        dlg = PersonaDialog(self.store, None, self)
        if dlg.exec():
            self._sync_mission()
            self._fill_personas(dlg.saved_id)
        elif first:
            self.back_requested.emit()

    def _edit(self) -> None:
        if not self.persona:
            return
        dlg = PersonaDialog(self.store, self.persona, self)
        if dlg.exec():
            self._sync_mission()
            self._fill_personas(None if dlg.deleted else self.pid)
            if dlg.deleted and not self.store.list_personas():
                self.back_requested.emit()

    def _facts(self) -> None:
        if self.persona:
            FactsDialog(self.store, self.persona, self).exec()

    def _clear(self) -> None:
        if self.persona and not self.worker and QMessageBox.question(
                self, "Effacer", "Effacer toute la discussion ? Ses souvenirs sur toi sont conservés.") \
                == QMessageBox.StandardButton.Yes:
            self.store.clear_messages(self.pid)
            self._load()
