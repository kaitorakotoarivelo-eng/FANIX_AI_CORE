"""Fenêtres : Paramètres, Mémoire, Agents, Journal."""
from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)
from PySide6.QtCore import Qt

from ..prompts import TEMPLATES


class SettingsDialog(QDialog):
    def __init__(self, svc, parent=None):
        super().__init__(parent)
        self.svc, self.cfg = svc, svc.cfg
        self.setWindowTitle("Paramètres")
        self.resize(640, 560)
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs)

        # --- Moteur ---
        eng = QWidget()
        f = QFormLayout(eng)
        self.model = QLineEdit(self.cfg["model_path"])
        self.engine = QLineEdit(self.cfg["engine_path"])
        f.addRow("Modèle (.gguf)", self._with_browse(self.model, "Modèles GGUF (*.gguf)"))
        f.addRow("Moteur KoboldCpp", self._with_browse(self.engine, "Programmes (*.exe);;Tous (*)"))
        self.mode = QComboBox()
        self.mode.addItem("GPU AMD (Vulkan)", "vulkan")
        self.mode.addItem("CPU uniquement", "cpu")
        self.mode.setCurrentIndex(max(0, self.mode.findData(self.cfg["gpu_mode"])))
        f.addRow("Calcul", self.mode)
        self.auto = QCheckBox("Réglage automatique selon le modèle et ma carte graphique (recommandé)")
        self.auto.setChecked(bool(self.cfg["auto_tune"]))
        f.addRow("", self.auto)
        self.vram = self._spin(0, 65536, self.cfg["vram_mb"])
        self.vram.setToolTip("0 = détection automatique. Exemple : 8192 pour 8 Go.")
        f.addRow("VRAM de la carte (Mo, 0 = auto)", self.vram)
        self.layers = self._spin(0, 200, self.cfg["gpu_layers"])
        f.addRow("Couches GPU (si réglage auto coupé)", self.layers)
        self.device = QLineEdit(str(self.cfg["vulkan_device"]))
        self.device.setPlaceholderText("vide = automatique (0, 1… si plusieurs GPU)")
        f.addRow("Numéro du GPU Vulkan", self.device)
        self.ctx = self._spin(512, 131072, self.cfg["context_size"])
        f.addRow("Taille du contexte", self.ctx)
        self.threads = self._spin(0, 128, self.cfg["threads"])
        f.addRow("Threads CPU (0 = auto)", self.threads)
        self.port = self._spin(1024, 65535, self.cfg["port"])
        f.addRow("Port du moteur", self.port)
        self.flash = QCheckBox("Activer FlashAttention (si ta version le gère bien)")
        self.flash.setChecked(bool(self.cfg["flash_attention"]))
        f.addRow("", self.flash)
        self.extra = QLineEdit(self.cfg["extra_args"])
        self.extra.setPlaceholderText("arguments KoboldCpp supplémentaires (avancé)")
        f.addRow("Arguments extra", self.extra)
        tabs.addTab(eng, "Moteur")

        # --- Génération ---
        gen = QWidget()
        g = QFormLayout(gen)
        self.template = QComboBox()
        for k, v in TEMPLATES.items():
            self.template.addItem(v, k)
        self.template.setCurrentIndex(max(0, self.template.findData(self.cfg["prompt_template"])))
        g.addRow("Format de discussion", self.template)
        self.think = QComboBox()
        self.think.addItem("Désactivée (plus rapide, recommandé)", "off")
        self.think.addItem("Activée mais masquée", "hide")
        self.think.addItem("Activée et affichée", "show")
        self.think.setCurrentIndex(max(0, self.think.findData(self.cfg["think_mode"])))
        g.addRow("Réflexion (Qwen3 / 3.5)", self.think)
        self.temp = self._dspin(0.0, 2.0, self.cfg["temperature"])
        self.top_p = self._dspin(0.0, 1.0, self.cfg["top_p"])
        self.top_k = self._spin(0, 200, self.cfg["top_k"])
        self.rep = self._dspin(1.0, 2.0, self.cfg["rep_pen"])
        self.maxt = self._spin(16, 8192, self.cfg["max_tokens"])
        g.addRow("Température", self.temp)
        g.addRow("Top P", self.top_p)
        g.addRow("Top K", self.top_k)
        g.addRow("Pénalité de répétition", self.rep)
        g.addRow("Longueur max. de réponse (jetons)", self.maxt)
        self.system = QPlainTextEdit(self.cfg["system_prompt"])
        self.system.setFixedHeight(130)
        g.addRow("Consigne système", self.system)
        tabs.addTab(gen, "Génération")

        # --- API locale ---
        api = QWidget()
        a = QFormLayout(api)
        self.api_on = QCheckBox("Activer l'API locale de FANIX (pour les futurs agents)")
        self.api_on.setChecked(bool(self.cfg["api_enabled"]))
        a.addRow("", self.api_on)
        self.api_port = self._spin(1024, 65535, self.cfg["api_port"])
        a.addRow("Port de l'API", self.api_port)
        info = QLabel("Accessible uniquement depuis cet ordinateur (127.0.0.1) et protégée par un jeton.\n"
                      "Jeton : " + (self.cfg["api_token"] or "(sera créé à la première activation)"))
        info.setWordWrap(True)
        info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        a.addRow(info)
        tabs.addTab(api, "API locale")

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Save).setText("Enregistrer")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("Annuler")
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    @staticmethod
    def _spin(lo, hi, val) -> QSpinBox:
        s = QSpinBox()
        s.setRange(lo, hi)
        s.setValue(int(val))
        return s

    @staticmethod
    def _dspin(lo, hi, val) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setSingleStep(0.05)
        s.setDecimals(2)
        s.setValue(float(val))
        return s

    def _with_browse(self, edit: QLineEdit, filt: str) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(edit, 1)
        b = QPushButton("Parcourir…")

        def pick():
            start = str(Path(edit.text()).parent) if edit.text() else ""
            p, _ = QFileDialog.getOpenFileName(self, "Choisir un fichier", start, filt)
            if p:
                edit.setText(p)
        b.clicked.connect(pick)
        h.addWidget(b)
        return w

    def _save(self) -> None:
        self.cfg.update(
            model_path=self.model.text().strip(), engine_path=self.engine.text().strip(),
            gpu_mode=self.mode.currentData(), gpu_layers=self.layers.value(),
            auto_tune=self.auto.isChecked(), vram_mb=self.vram.value(), think_mode=self.think.currentData(),
            vulkan_device=self.device.text().strip(), context_size=self.ctx.value(),
            threads=self.threads.value(), port=self.port.value(), flash_attention=self.flash.isChecked(),
            extra_args=self.extra.text().strip(), prompt_template=self.template.currentData(),
            temperature=self.temp.value(), top_p=self.top_p.value(), top_k=self.top_k.value(),
            rep_pen=self.rep.value(), max_tokens=self.maxt.value(),
            system_prompt=self.system.toPlainText().strip(),
            api_enabled=self.api_on.isChecked(), api_port=self.api_port.value())
        if self.cfg["api_enabled"]:
            self.svc.api.stop()
            if not self.svc.api.start():
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.warning(self, "API locale", self.svc.api.error)
        else:
            self.svc.api.stop()
        self.accept()


class MemoryDialog(QDialog):
    """Notes que FANIX reçoit à chaque discussion (ajoutées à sa consigne système)."""

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Mémoire de FANIX")
        self.resize(540, 460)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Ces notes sont données à FANIX au début de chaque discussion.\n"
                             "Exemple : « Je m'appelle Alex, réponds de façon concise. »"))
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Nouvelle note à retenir…")
        self.edit.returnPressed.connect(self._add)
        row.addWidget(self.edit, 1)
        b = QPushButton("Ajouter")
        b.clicked.connect(self._add)
        row.addWidget(b)
        d = QPushButton("Supprimer la note")
        d.clicked.connect(self._delete)
        row.addWidget(d)
        lay.addLayout(row)
        self._reload()

    def _reload(self) -> None:
        self.list.clear()
        for m in self.db.list_memory():
            it = QListWidgetItem(m["text"])
            it.setData(Qt.ItemDataRole.UserRole, m["id"])
            self.list.addItem(it)

    def _add(self) -> None:
        if self.edit.text().strip():
            self.db.add_memory(self.edit.text())
            self.edit.clear()
            self._reload()

    def _delete(self) -> None:
        it = self.list.currentItem()
        if it:
            self.db.delete_memory(it.data(Qt.ItemDataRole.UserRole))
            self._reload()


class JournalDialog(QDialog):
    def __init__(self, journal, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Journal des opérations")
        self.resize(760, 460)
        lay = QVBoxLayout(self)
        txt = QPlainTextEdit()
        txt.setReadOnly(True)
        lines = journal.tail(300)
        txt.setPlainText("\n".join(lines) if lines else "Le journal est vide pour le moment.")
        lay.addWidget(txt)
