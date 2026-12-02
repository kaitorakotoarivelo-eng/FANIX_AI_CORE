"""FANIX AI CORE — point d'entrée."""
import logging
import sys
import traceback

from fanix.paths import data_dir

logging.basicConfig(filename=str(data_dir() / "fanix.log"), level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8")


def _fatal(msg: str) -> None:
    logging.error(msg)
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg, "FANIX AI CORE", 0x10)  # type: ignore[attr-defined]
    except Exception:
        print(msg, file=sys.stderr)


def main() -> int:
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        _fatal("PySide6 n'est pas installé.\nLance INSTALLER.bat puis relance FANIX.")
        return 1
    try:
        from fanix import APP_NAME
        from fanix.services import build_services
        from fanix.ui.main_window import EngineBridge, MainWindow
        from fanix.ui.theme import STYLESHEET

        app = QApplication(sys.argv)
        app.setQuitOnLastWindowClosed(False)   # FANIX reste actif dans la zone de notification
        app.setApplicationName(APP_NAME)
        app.setStyleSheet(STYLESHEET)
        bridge = EngineBridge()
        svc = build_services(on_state=bridge.state.emit, on_log=bridge.log.emit, on_event=bridge.event.emit,
                             on_run=bridge.run.emit)
        win = MainWindow(svc, bridge, start_hidden="--minimized" in sys.argv)
        return app.exec()
    except Exception:
        _fatal("FANIX a rencontré une erreur au démarrage :\n\n" + traceback.format_exc()[-1500:])
        return 1


if __name__ == "__main__":
    sys.exit(main())
