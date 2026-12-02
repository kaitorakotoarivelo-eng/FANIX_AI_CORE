"""Page de discussion : barre latérale, messages en streaming, recherche web, commandes, saisie."""
from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem,
                               QMenu, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .. import commands
from ..client import CancelToken, EngineError
from ..think import split_think
from ..websearch import NO_WEB_NOTE, WEB_SYSTEM_NOTE, gather_web_context, needs_web, today_fr
from .settings import JournalDialog, MemoryDialog, SettingsDialog
from .theme import BAD, OK, WARN


class GenerateWorker(QThread):
    chunk = Signal(str)
    failed = Signal(str)
    done = Signal()
    status = Signal(str)
    sources = Signal(list)

    def __init__(self, svc, template, system, messages, params, no_think=False, web_query=None, notes=True):
        super().__init__()
        self.notes = notes
        self.svc, self.template, self.system = svc, template, system
        self.messages, self.params, self.no_think, self.web_query = messages, params, no_think, web_query
        self.token = CancelToken()

    def run(self):
        try:
            system = self.system
            web = None
            if self.web_query:
                self.status.emit("Recherche sur le web…")
                try:
                    web = gather_web_context(self.web_query, self.svc.http, n=3)
                except Exception:  # noqa: BLE001  (réseau coupé, site bloqué…)
                    self.status.emit("Recherche web indisponible : réponse sans sources…")
            if web and web.sources:
                system += WEB_SYSTEM_NOTE.format(date=today_fr(), context=web.text)
                self.sources.emit(web.sources)
            elif self.notes:
                system += NO_WEB_NOTE.format(date=today_fr())
            lock = self.svc.llm_lock
            while not lock.acquire(timeout=0.3):   # une tâche d'agent utilise peut-être le cerveau
                if self.token.is_set():
                    self.done.emit()
                    return
                self.status.emit("En attente du cerveau (une tâche d'agent est en cours)…")
            try:
                self.status.emit("")
                for piece in self.svc.client.stream(self.template, system, self.messages, self.params,
                                                    self.token, self.no_think):
                    self.chunk.emit(piece)
            finally:
                lock.release()
            self.done.emit()
        except EngineError as e:
            self.failed.emit(str(e))
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"Erreur inattendue : {e}")

    def stop(self):
        self.token.cancel()


class CommandWorker(QThread):
    result = Signal(str)
    failed = Signal(str)

    def __init__(self, svc, text):
        super().__init__()
        self.svc, self.text = svc, text

    def run(self):
        try:
            self.result.emit(commands.handle(self.text, self.svc))
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"La commande a échoué : {e}")

    def stop(self):
        pass


class Bubble(QFrame):
    def __init__(self, role: str, text: str = "", who_name: str | None = None):
        super().__init__()
        self.role, self.text = role, text
        self.setObjectName({"user": "bubble_user", "error": "bubble_error"}.get(role, "bubble_assistant"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        head = QHBoxLayout()
        who = QLabel(who_name or {"user": "VOUS", "assistant": "FANIX", "error": "ERREUR"}[role])
        who.setObjectName("who")
        head.addWidget(who)
        head.addStretch(1)
        if role == "assistant":
            self.copy_btn = QPushButton("Copier")
            self.copy_btn.setObjectName("mini")
            self.copy_btn.clicked.connect(self._copy)
            head.addWidget(self.copy_btn)
        lay.addLayout(head)
        self.body = QLabel()
        self.body.setWordWrap(True)
        self.body.setOpenExternalLinks(True)
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                          Qt.TextInteractionFlag.LinksAccessibleByMouse)
        lay.addWidget(self.body)
        self.set_text(text)

    def set_text(self, text: str, final: bool = True) -> None:
        self.text = text
        if self.role == "assistant" and final and text:
            self.body.setTextFormat(Qt.TextFormat.MarkdownText)
        else:
            self.body.setTextFormat(Qt.TextFormat.PlainText)
        self.body.setText(text)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.text)
        self.copy_btn.setText("Copié ✓")
        QTimer.singleShot(1500, lambda: self.copy_btn.setText("Copier"))


class ChatInput(QPlainTextEdit):
    submitted = Signal()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
                e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.submitted.emit()
            return
        super().keyPressEvent(e)


class ChatPage(QWidget):
    engine_stop_requested = Signal()
    open_agents = Signal()
    open_companion = Signal()

    def __init__(self, svc):
        super().__init__()
        self.svc = svc
        self.setObjectName("root")
        self.conv_id = None
        self.worker = None
        self.current_bubble = None
        self.buffer = ""
        self.sources: list = []
        self._engine_ready = False

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # --- barre latérale ---
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(270)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(14, 16, 14, 14)
        brand = QLabel("FANIX")
        brand.setObjectName("title")
        brand.setStyleSheet("font-size: 22px;")
        sl.addWidget(brand)
        self.btn_new = QPushButton("＋  Nouvelle discussion")
        self.btn_new.clicked.connect(self.new_chat)
        sl.addWidget(self.btn_new)
        self.list = QListWidget()
        self.list.itemClicked.connect(self._on_item)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        sl.addWidget(self.list, 1)
        self.btn_companion = QPushButton("💬  Compagnon")
        self.btn_companion.clicked.connect(self.open_companion.emit)
        sl.addWidget(self.btn_companion)
        self.btn_agents = QPushButton("Centre agents")
        self.btn_agents.clicked.connect(self.open_agents.emit)
        sl.addWidget(self.btn_agents)
        for text, fn in (("Mémoire", self._memory), ("Journal", self._journal), ("Paramètres", self._settings)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            sl.addWidget(b)
        root.addWidget(side)

        # --- zone principale ---
        main = QVBoxLayout()
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        top = QWidget()
        top.setObjectName("topbar")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(20, 10, 20, 10)
        self.dot = QLabel("●")
        self.status = QLabel("")
        self.status.setObjectName("status")
        tl.addWidget(self.dot)
        tl.addWidget(self.status)
        tl.addStretch(1)
        self.btn_engine = QPushButton("Arrêter le cerveau")
        self.btn_engine.setObjectName("danger")
        self.btn_engine.clicked.connect(self.engine_stop_requested.emit)
        tl.addWidget(self.btn_engine)
        main.addWidget(top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.msg_host = QWidget()
        self.msg_layout = QVBoxLayout(self.msg_host)
        self.msg_layout.setContentsMargins(24, 18, 24, 18)
        self.msg_layout.setSpacing(12)
        self.msg_layout.addStretch(1)
        self.scroll.setWidget(self.msg_host)
        main.addWidget(self.scroll, 1)

        bottom = QWidget()
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(24, 10, 24, 18)
        self.input = ChatInput()
        self.input.setPlaceholderText("Écris à FANIX…  (Entrée pour envoyer · Maj+Entrée = nouvelle ligne · /aide pour les commandes)")
        self.input.setFixedHeight(72)
        self.input.submitted.connect(self.send_or_stop)
        bl.addWidget(self.input, 1)
        col = QVBoxLayout()
        self.web = QComboBox()
        self.web.addItem("🌐 Web : auto", "auto")
        self.web.addItem("🌐 Web : toujours", "always")
        self.web.addItem("🌐 Web : jamais", "never")
        self.web.setToolTip("Auto : FANIX cherche sur internet quand la question porte sur l'actualité, un prix, la météo…")
        self.web.setCurrentIndex(max(0, self.web.findData(self.svc.cfg["web_mode"])))
        self.web.currentIndexChanged.connect(lambda: self.svc.cfg.update(web_mode=self.web.currentData()))
        col.addWidget(self.web)
        self.btn_send = QPushButton("Envoyer")
        self.btn_send.setObjectName("send")
        self.btn_send.clicked.connect(self.send_or_stop)
        col.addWidget(self.btn_send)
        bl.addLayout(col)
        main.addWidget(bottom)
        root.addLayout(main, 1)

        self.set_engine_state("stopped", "", "")
        self.refresh_list()
        self.show_welcome()

    # --- état du cerveau -------------------------------------------------
    def set_engine_state(self, state: str, message: str, model: str) -> None:
        colors = {"ready": OK, "error": BAD, "stopped": "#6f86a6"}
        color = colors.get(state, WARN)
        self.dot.setStyleSheet(f"color: {color}; font-size: 16px;")
        if state == "ready":
            self.status.setText(f"CERVEAU CONNECTÉ  ·  {model}" if model else "CERVEAU CONNECTÉ")
        elif state == "error":
            self.status.setText("CERVEAU HORS LIGNE : " + message)
        else:
            self.status.setText("CERVEAU NON CONNECTÉ")
        self.status.setStyleSheet(f"color: {color};")
        self._engine_ready = state == "ready"
        self._update_send_enabled()

    def _update_send_enabled(self) -> None:
        self.btn_send.setEnabled(self._engine_ready or self.worker is not None)

    def set_unread(self, n: int) -> None:
        self.btn_agents.setText(f"Centre agents  ({n})" if n else "Centre agents")

    # --- liste des conversations -----------------------------------------
    def refresh_list(self) -> None:
        self.list.clear()
        for c in self.svc.db.list_conversations():
            it = QListWidgetItem(c["title"])
            it.setData(Qt.ItemDataRole.UserRole, c["id"])
            self.list.addItem(it)
            if c["id"] == self.conv_id:
                self.list.setCurrentItem(it)

    def _on_item(self, item) -> None:
        if self.worker:
            return
        self.load_conversation(item.data(Qt.ItemDataRole.UserRole))

    def _menu(self, pos) -> None:
        item = self.list.itemAt(pos)
        if not item or self.worker:
            return
        cid = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        a_ren, a_del = menu.addAction("Renommer"), menu.addAction("Supprimer")
        act = menu.exec(self.list.mapToGlobal(pos))
        if act == a_ren:
            name, ok = QInputDialog.getText(self, "Renommer", "Nouveau titre :", text=item.text())
            if ok and name.strip():
                self.svc.db.rename_conversation(cid, name.strip())
                self.refresh_list()
        elif act == a_del:
            if QMessageBox.question(self, "Supprimer", "Supprimer cette discussion définitivement ?") \
                    == QMessageBox.StandardButton.Yes:
                self.svc.db.delete_conversation(cid)
                if cid == self.conv_id:
                    self.new_chat()
                self.refresh_list()

    # --- affichage ---------------------------------------------------------
    def _clear_messages(self) -> None:
        while self.msg_layout.count() > 1:
            item = self.msg_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _add_bubble(self, role: str, text: str = "") -> Bubble:
        b = Bubble(role, text)
        row = QHBoxLayout()
        if role == "user":
            row.addSpacing(90)
            row.addWidget(b, 1)
        else:
            row.addWidget(b, 1)
            row.addSpacing(90)
        holder = QWidget()
        holder.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        self.msg_layout.insertWidget(self.msg_layout.count() - 1, holder)
        self._scroll_bottom()
        return b

    def _scroll_bottom(self) -> None:
        QTimer.singleShot(20, lambda: self.scroll.verticalScrollBar().setValue(
            self.scroll.verticalScrollBar().maximum()))

    def show_welcome(self) -> None:
        self._clear_messages()
        w = QLabel("Cerveau local prêt. Écris ton premier message.\nTape /aide pour voir les commandes "
                   "(/web, /reseau, /rappel…).")
        w.setObjectName("muted")
        w.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.msg_layout.insertWidget(0, w)

    def new_chat(self) -> None:
        if self.worker:
            return
        self.conv_id = None
        self.show_welcome()
        self.list.clearSelection()
        self.input.setFocus()

    def load_conversation(self, cid: int) -> None:
        self.conv_id = cid
        self._clear_messages()
        for m in self.svc.db.get_messages(cid):
            self._add_bubble(m["role"], m["content"])
        self._scroll_bottom()

    # --- envoi / réception -------------------------------------------------
    def _system_prompt(self) -> str:
        system = self.svc.cfg["system_prompt"]
        notes = [m["text"] for m in self.svc.db.list_memory()]
        if notes:
            system += "\n\nInformations à retenir :\n" + "\n".join(f"- {n}" for n in notes)
        return system

    def send_or_stop(self) -> None:
        if self.worker:
            self.worker.stop()
            return
        text = self.input.toPlainText().strip()
        if not text:
            return
        is_cmd = commands.is_command(text)
        if not is_cmd and not self._engine_ready:
            return
        db = self.svc.db
        if self.conv_id is None:
            self.conv_id = db.create_conversation(text.replace("\n", " ")[:40] or "Nouvelle discussion")
            self._clear_messages()
        db.add_message(self.conv_id, "user", text)
        self.input.clear()
        self._add_bubble("user", text)
        self.refresh_list()
        self.buffer, self.sources = "", []
        if is_cmd:
            self.current_bubble = self._add_bubble("assistant", "…")
            self.worker = CommandWorker(self.svc, text)
            self.worker.result.connect(self._on_command_result)
            self.worker.failed.connect(self._on_failed)
        else:
            history = [{"role": m["role"], "content": m["content"]} for m in db.get_messages(self.conv_id)]
            mode = self.svc.cfg["web_mode"]
            use_web = mode == "always" or (mode == "auto" and needs_web(text))
            tpl, no_think, params = self.svc.engine.gen_settings()
            self.current_bubble = self._add_bubble("assistant", "…")
            self.worker = GenerateWorker(self.svc, tpl, self._system_prompt(), history, params, no_think,
                                         text if use_web else None)
            self.worker.chunk.connect(self._on_chunk)
            self.worker.failed.connect(self._on_failed)
            self.worker.done.connect(self._on_done)
            self.worker.status.connect(self._on_status)
            self.worker.sources.connect(self._on_sources)
        self.worker.finished.connect(self._on_thread_finished)
        self.btn_send.setText("Arrêter")
        self.btn_send.setEnabled(True)
        self.worker.start()
        self.svc.journal.log("chat_envoye", conversation=self.conv_id, commande=is_cmd)

    def _visible(self, raw: str) -> tuple[str, bool]:
        """Texte à afficher/enregistrer (blocs <think> retirés sauf si l'utilisateur veut les voir)."""
        if self.svc.cfg["think_mode"] == "show":
            return raw, False
        return split_think(raw)

    def _on_status(self, msg: str) -> None:
        if self.current_bubble and not self.buffer:
            self.current_bubble.set_text(msg or "…", final=False)

    def _on_sources(self, sources: list) -> None:
        self.sources = sources

    def _on_chunk(self, piece: str) -> None:
        self.buffer += piece
        if self.current_bubble:
            bar = self.scroll.verticalScrollBar()
            near_bottom = bar.value() >= bar.maximum() - 80
            visible, thinking = self._visible(self.buffer)
            self.current_bubble.set_text(visible if visible else ("Réflexion en cours…" if thinking else "…"),
                                         final=False)
            if near_bottom:
                self._scroll_bottom()

    def _with_sources(self, text: str) -> str:
        if self.sources and text:
            text += "\n\nSources :\n" + "\n".join(f"[{i}] {t} — {u}" for i, (t, u) in enumerate(self.sources, 1))
        return text

    def _on_done(self) -> None:
        text = self._with_sources(self._visible(self.buffer)[0].strip())
        if self.current_bubble:
            if text:
                self.current_bubble.set_text(text, final=True)
                self.svc.db.add_message(self.conv_id, "assistant", text)
            else:
                self.current_bubble.set_text("(aucune réponse reçue)", final=False)

    def _on_command_result(self, text: str) -> None:
        if self.current_bubble:
            self.current_bubble.set_text(text, final=True)
        self.svc.db.add_message(self.conv_id, "assistant", text)

    def _on_failed(self, message: str) -> None:
        partial = self._with_sources(self._visible(self.buffer)[0].strip())
        if self.current_bubble:
            if partial:
                self.current_bubble.set_text(partial, final=True)
                self.svc.db.add_message(self.conv_id, "assistant", partial)
            else:
                self.current_bubble.parentWidget().deleteLater()
        self._add_bubble("error", message)
        self.svc.journal.log("chat_erreur", message=message)

    def _on_thread_finished(self) -> None:
        self.worker.deleteLater()
        self.worker = None
        self.current_bubble = None
        self.btn_send.setText("Envoyer")
        self._update_send_enabled()
        self.refresh_list()
        self.input.setFocus()

    def shutdown(self) -> None:
        if self.worker:
            self.worker.stop()
            self.worker.wait(3000)

    # --- fenêtres annexes ----------------------------------------------------
    def _memory(self) -> None:
        MemoryDialog(self.svc.db, self).exec()

    def _journal(self) -> None:
        JournalDialog(self.svc.journal, self).exec()

    def _settings(self) -> None:
        if SettingsDialog(self.svc, self).exec():
            QMessageBox.information(self, "Paramètres enregistrés",
                                    "Réglages de génération appliqués. Les réglages du moteur "
                                    "(GPU, contexte, port…) s'appliquent au prochain démarrage du cerveau.")
