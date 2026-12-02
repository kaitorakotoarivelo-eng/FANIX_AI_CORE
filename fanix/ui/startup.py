"""Écran de démarrage : choix du cerveau, du moteur, réglage automatique et bouton DÉMARRER FANIX."""
import webbrowser
from pathlib import Path

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QVBoxLayout, QWidget)

from .. import hardware, tuning
from ..downloader import KOBOLDCPP_PAGE, KOBOLDCPP_URL, DownloadError, download
from ..engine import ERROR, LOADING, READY, STARTING, STOPPED, EngineManager
from ..paths import app_dir
from .settings import SettingsDialog
from .theme import BAD, OK, WARN


class DownloadWorker(QThread):
    progress = Signal(int, str)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, url: str, dest: Path):
        super().__init__()
        self.url, self.dest = url, dest

    def run(self):
        def cb(d: int, t: int) -> None:
            txt = f"{d / 1e6:.0f} / {t / 1e6:.0f} Mo" if t else f"{d / 1e6:.0f} Mo"
            self.progress.emit(int(d * 100 / t) if t else 0, txt)
        try:
            self.done.emit(str(download(self.url, self.dest, cb)))
        except DownloadError as e:
            self.failed.emit(str(e))
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"Erreur inattendue : {e}")


class StartupPage(QWidget):
    start_requested = Signal()
    open_agents = Signal()
    open_companion = Signal()

    def __init__(self, svc):
        super().__init__()
        self.svc, self.cfg = svc, svc.cfg
        self.dl = None
        self._then_start = False
        self.setObjectName("root")
        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame()
        card.setObjectName("card")
        card.setFixedWidth(680)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(36, 28, 36, 26)
        lay.setSpacing(10)
        outer.addWidget(card, alignment=Qt.AlignmentFlag.AlignCenter)

        title = QLabel("FANIX AI CORE")
        title.setObjectName("title")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub = QLabel("CERVEAU LOCAL  ·  KOBOLDCPP")
        sub.setObjectName("subtitle")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(title)
        lay.addWidget(sub)
        lay.addSpacing(8)

        # 1. Modèle
        lay.addWidget(self._h2("1 · CERVEAU (modèle .gguf)"))
        row = QHBoxLayout()
        self.model_combo = QComboBox()
        self.model_combo.setMinimumWidth(300)
        self.model_combo.currentIndexChanged.connect(self._model_picked)
        row.addWidget(self.model_combo, 1)
        self.btn_model = QPushButton("Choisir un modèle…")
        self.btn_model.clicked.connect(self.choose_model)
        row.addWidget(self.btn_model)
        lay.addLayout(row)

        # 2. Moteur
        lay.addWidget(self._h2("2 · MOTEUR (KoboldCpp)"))
        self.engine_label = QLabel()
        self.engine_label.setWordWrap(True)
        lay.addWidget(self.engine_label)
        row = QHBoxLayout()
        self.btn_detect = QPushButton("Détecter")
        self.btn_detect.clicked.connect(self.auto_detect_engine)
        self.btn_download = QPushButton("Télécharger KoboldCpp")
        self.btn_download.clicked.connect(self.download_engine)
        self.btn_engine = QPushButton("Choisir…")
        self.btn_engine.clicked.connect(self.choose_engine)
        for b in (self.btn_detect, self.btn_download, self.btn_engine):
            row.addWidget(b)
        lay.addLayout(row)
        self.dl_bar = QProgressBar()
        self.dl_bar.setRange(0, 100)
        self.dl_bar.setTextVisible(False)
        self.dl_bar.hide()
        lay.addWidget(self.dl_bar)
        self.dl_label = QLabel()
        self.dl_label.setObjectName("muted")
        self.dl_label.hide()
        lay.addWidget(self.dl_label)

        # 3. Mon PC
        lay.addWidget(self._h2("3 · MON PC"))
        gpus = hardware.detect_gpus()
        self.gpu_label = QLabel(f"Carte graphique détectée : {gpus[0].name} — {gpus[0].vram_mb / 1024:.0f} Go"
                                if gpus else "Carte graphique non détectée : indique la VRAM ci-dessous.")
        self.gpu_label.setObjectName("muted")
        lay.addWidget(self.gpu_label)
        row = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.addItem("GPU AMD (Vulkan)", "vulkan")
        self.mode.addItem("CPU uniquement (lent)", "cpu")
        self.vram = QComboBox()
        self.vram.addItem("VRAM : automatique", 0)
        for gb in (2, 3, 4, 6, 8, 12, 16):
            self.vram.addItem(f"VRAM : {gb} Go", gb * 1024)
        row.addWidget(self.mode)
        row.addWidget(self.vram)
        lay.addLayout(row)
        self.plan_label = QLabel()
        self.plan_label.setWordWrap(True)
        lay.addWidget(self.plan_label)
        self.notes_label = QLabel()
        self.notes_label.setWordWrap(True)
        self.notes_label.setStyleSheet(f"color: {WARN};")
        lay.addWidget(self.notes_label)

        lay.addSpacing(4)
        self.btn_start = QPushButton("DÉMARRER FANIX")
        self.btn_start.setObjectName("primary")
        self.btn_start.clicked.connect(self._on_start)
        lay.addWidget(self.btn_start)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        lay.addWidget(self.progress)
        self.status = QLabel()
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.status)

        row = QHBoxLayout()
        self.btn_log = QPushButton("Afficher le journal du moteur")
        self.btn_log.setObjectName("link")
        self.btn_log.clicked.connect(self._toggle_log)
        self.btn_settings = QPushButton("Paramètres")
        self.btn_settings.setObjectName("link")
        self.btn_settings.clicked.connect(self._settings)
        self.btn_agents = QPushButton("Centre agents")
        self.btn_agents.setObjectName("link")
        self.btn_agents.setToolTip("Les agents fonctionnent même sans le cerveau")
        self.btn_agents.clicked.connect(self.open_agents.emit)
        row.addWidget(self.btn_log)
        row.addStretch(1)
        self.btn_comp = QPushButton("Compagnon")
        self.btn_comp.setObjectName("link")
        self.btn_comp.clicked.connect(self.open_companion.emit)
        row.addWidget(self.btn_comp)
        row.addWidget(self.btn_agents)
        row.addWidget(self.btn_settings)
        lay.addLayout(row)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1000)
        self.log.setFixedHeight(140)
        self.log.hide()
        lay.addWidget(self.log)

        self.mode.currentIndexChanged.connect(self._hw_changed)
        self.vram.currentIndexChanged.connect(self._hw_changed)
        self.refresh_from_config()
        self.set_state(STOPPED, "EN ATTENTE DU DÉMARRAGE", 0)

    @staticmethod
    def _h2(text: str) -> QLabel:
        l = QLabel(text)
        l.setObjectName("h2")
        return l

    # --- config <-> widgets --------------------------------------------
    def refresh_from_config(self) -> None:
        for w in (self.model_combo, self.mode, self.vram):
            w.blockSignals(True)
        self.model_combo.clear()
        current = self.cfg["model_path"]
        paths = [p for p in self.cfg["recent_models"] if Path(p).is_file()]
        if current and Path(current).is_file() and current not in paths:
            paths.insert(0, current)
        for p in paths:
            self.model_combo.addItem(Path(p).name, p)
        if not paths:
            self.model_combo.addItem("Aucun modèle sélectionné", "")
        elif current in paths:
            self.model_combo.setCurrentIndex(paths.index(current))
        self.engine_label.setText(self.cfg["engine_path"] or "Aucun moteur sélectionné : clique sur "
                                  "« Télécharger KoboldCpp » ou « Détecter ».")
        self.mode.setCurrentIndex(max(0, self.mode.findData(self.cfg["gpu_mode"])))
        idx = self.vram.findData(int(self.cfg["vram_mb"]))
        self.vram.setCurrentIndex(idx if idx >= 0 else 0)
        for w in (self.model_combo, self.mode, self.vram):
            w.blockSignals(False)
        self.refresh_plan()

    def refresh_plan(self) -> None:
        mp = self.cfg["model_path"]
        if not mp or not Path(mp).is_file():
            self.plan_label.setText("Choisis un modèle pour voir le réglage automatique.")
            self.notes_label.setText("")
            return
        plan = tuning.make_plan(self.cfg, tune=bool(self.cfg["auto_tune"]))
        self.plan_label.setText("Réglage : " + plan.summary)
        self.notes_label.setText("\n".join(plan.notes))

    def apply_to_config(self) -> None:
        self.cfg.update(gpu_mode=self.mode.currentData(), vram_mb=int(self.vram.currentData()))

    def _hw_changed(self) -> None:
        self.apply_to_config()
        self.refresh_plan()

    def _model_picked(self) -> None:
        path = self.model_combo.currentData()
        if path:
            self.cfg.update(model_path=path)
            self.refresh_plan()

    def choose_model(self) -> None:
        start = str(Path(self.cfg["model_path"]).parent) if self.cfg["model_path"] else ""
        path, _ = QFileDialog.getOpenFileName(self, "Choisir un modèle", start,
                                              "Modèles GGUF (*.gguf);;Tous les fichiers (*)")
        if path:
            recents = [path] + [p for p in self.cfg["recent_models"] if p != path]
            self.cfg.update(model_path=path, recent_models=recents[:8])
            self.refresh_from_config()

    def choose_engine(self) -> None:
        filt = "KoboldCpp (koboldcpp*.exe);;Programmes (*.exe);;Tous les fichiers (*)"
        path, _ = QFileDialog.getOpenFileName(self, "Choisir KoboldCpp", "", filt)
        if path:
            self.cfg.update(engine_path=path)
            self.refresh_from_config()

    def auto_detect_engine(self) -> None:
        found = EngineManager.find_engine()
        if found:
            self.cfg.update(engine_path=str(found))
            self.refresh_from_config()
            self.set_state(STOPPED, f"KoboldCpp trouvé : {found}", 0)
        else:
            self.set_state(ERROR, "KoboldCpp est introuvable sur ce PC. Clique sur « Télécharger KoboldCpp ».", 0)

    # --- téléchargement de KoboldCpp ---------------------------------------
    def download_engine(self, ask: bool = True, then_start: bool = False) -> None:
        if self.dl:
            return
        if ask:
            r = QMessageBox.question(
                self, "Télécharger KoboldCpp",
                "FANIX va télécharger KoboldCpp (environ 70 Mo, version sans CUDA, compatible AMD/Vulkan) "
                "depuis la page officielle GitHub de KoboldCpp, dans le dossier « engine » de FANIX.\n\nContinuer ?")
            if r != QMessageBox.StandardButton.Yes:
                return
        self._then_start = then_start
        dest = app_dir() / "engine" / "koboldcpp_nocuda.exe"
        self.dl = DownloadWorker(KOBOLDCPP_URL, dest)
        self.dl.progress.connect(self._dl_progress)
        self.dl.done.connect(self._dl_done)
        self.dl.failed.connect(self._dl_failed)
        self.dl_bar.setValue(0)
        self.dl_bar.show()
        self.dl_label.show()
        self.btn_download.setEnabled(False)
        self.dl.start()

    def _dl_progress(self, pct: int, txt: str) -> None:
        self.dl_bar.setValue(pct)
        self.dl_label.setText("Téléchargement… " + txt)

    def _dl_finish(self) -> None:
        self.dl_bar.hide()
        self.dl_label.hide()
        self.btn_download.setEnabled(True)
        self.dl = None

    def _dl_done(self, path: str) -> None:
        self._dl_finish()
        self.cfg.update(engine_path=path)
        self.refresh_from_config()
        self.set_state(STOPPED, "KoboldCpp téléchargé.", 0)
        if self._then_start:
            self._then_start = False
            self._on_start()

    def _dl_failed(self, msg: str) -> None:
        self._dl_finish()
        self._then_start = False
        self.set_state(ERROR, msg + " Tu peux aussi le télécharger à la main (page ouverte).", 0)
        webbrowser.open(KOBOLDCPP_PAGE)

    # --- état ------------------------------------------------------------
    def set_state(self, state: str, message: str, progress: int) -> None:
        colors = {READY: OK, ERROR: BAD, STARTING: WARN, LOADING: WARN, STOPPED: "#6f86a6"}
        labels = {READY: "CERVEAU CONNECTÉ", ERROR: "ERREUR", STARTING: "DÉMARRAGE", LOADING: "CHARGEMENT",
                  STOPPED: "ÉTAT"}
        self.status.setStyleSheet(f"color: {colors.get(state, '#d6e4f5')};")
        self.status.setText(f"{labels.get(state, 'ÉTAT')} : {message}")
        self.progress.setValue(progress)
        busy = state in (STARTING, LOADING)
        for w in (self.btn_start, self.btn_model, self.btn_engine, self.btn_detect, self.model_combo,
                  self.mode, self.vram, self.btn_settings):
            w.setEnabled(not busy)
        self.btn_start.setText("CHARGEMENT…" if busy else "DÉMARRER FANIX")
        if state == ERROR:
            self.log.show()
            self.btn_log.setText("Masquer le journal du moteur")

    def append_log(self, line: str) -> None:
        self.log.appendPlainText(line)

    def _toggle_log(self) -> None:
        show = not self.log.isVisible()
        self.log.setVisible(show)
        self.btn_log.setText("Masquer le journal du moteur" if show else "Afficher le journal du moteur")

    def _settings(self) -> None:
        if SettingsDialog(self.svc, self).exec():
            self.refresh_from_config()

    def _on_start(self) -> None:
        ep = self.cfg["engine_path"]
        if not ep or not Path(ep).is_file():           # pas de moteur : FANIX s'en occupe tout seul
            found = EngineManager.find_engine()
            if found:
                self.cfg.update(engine_path=str(found))
                self.refresh_from_config()
            else:
                self.download_engine(ask=True, then_start=True)
                return
        self.apply_to_config()
        self.log.clear()
        self.start_requested.emit()
