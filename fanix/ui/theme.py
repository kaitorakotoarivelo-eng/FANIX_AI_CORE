"""Thème sombre futuriste (feuille de style Qt)."""

ACCENT = "#19e3ff"
OK = "#2cff9a"
WARN = "#ffb020"
BAD = "#ff4d6d"

STYLESHEET = """
* { font-family: 'Segoe UI', 'Inter', 'Arial'; font-size: 14px; color: #d6e4f5; }
QMainWindow, QDialog, QWidget#root { background: #070b13; }
QWidget#sidebar { background: #0b111c; border-right: 1px solid #16233a; }
QWidget#topbar { background: #0b111c; border-bottom: 1px solid #16233a; }
QLabel#title { font-size: 30px; font-weight: 700; letter-spacing: 6px; color: #19e3ff; }
QLabel#subtitle { color: #6f86a6; letter-spacing: 2px; }
QLabel#h2 { font-size: 15px; font-weight: 600; color: #9fc4ee; letter-spacing: 1px; }
QLabel#muted { color: #6f86a6; }
QLabel#status { font-weight: 600; letter-spacing: 1px; }
QFrame#card { background: #0d1522; border: 1px solid #1a2b45; border-radius: 12px; }
QFrame#bubble_user { background: #10243d; border: 1px solid #1d4a78; border-radius: 12px; }
QFrame#bubble_assistant { background: #0d1522; border: 1px solid #1a2b45; border-radius: 12px; }
QFrame#bubble_error { background: #2a0f18; border: 1px solid #7a2438; border-radius: 12px; }
QLabel#who { font-size: 11px; font-weight: 700; letter-spacing: 2px; color: #19e3ff; }
QPushButton { background: #111c2e; border: 1px solid #22385a; border-radius: 8px; padding: 8px 14px; }
QPushButton:hover { border-color: #19e3ff; background: #142540; }
QPushButton:disabled { color: #4b5b73; border-color: #17243a; }
QPushButton#primary { background: #0b3a4a; border: 1px solid #19e3ff; color: #e8fbff;
    font-weight: 700; letter-spacing: 3px; padding: 16px 28px; font-size: 16px; }
QPushButton#primary:hover { background: #0f5266; }
QPushButton#primary:disabled { background: #0c1a24; border-color: #1b3342; color: #4b6a78; }
QPushButton#send { background: #0b3a4a; border: 1px solid #19e3ff; font-weight: 700; padding: 10px 22px; }
QPushButton#danger { border-color: #7a2438; }
QPushButton#danger:hover { border-color: #ff4d6d; }
QPushButton#link { border: none; background: transparent; color: #6f86a6; text-align: left; padding: 4px 0; }
QPushButton#link:hover { color: #19e3ff; }
QPushButton#mini { padding: 3px 10px; font-size: 12px; }
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: #0a111d; border: 1px solid #1d3050; border-radius: 8px; padding: 6px 8px;
    selection-background-color: #19e3ff; selection-color: #04121a; }
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus { border-color: #19e3ff; }
QComboBox QAbstractItemView { background: #0a111d; selection-background-color: #12405a; }
QListWidget { background: transparent; border: none; outline: none; }
QListWidget::item { padding: 9px 10px; border-radius: 8px; color: #b8cbe6; }
QListWidget::item:selected { background: #12304d; color: #e8fbff; }
QListWidget::item:hover { background: #0f2036; }
QProgressBar { background: #0a111d; border: 1px solid #1d3050; border-radius: 6px; height: 12px; text-align: center;
    font-size: 10px; color: transparent; }
QProgressBar::chunk { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #0aa5c0, stop:1 #19e3ff); border-radius: 5px; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #1d3050; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #2a4a78; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QTabWidget::pane { border: 1px solid #1a2b45; border-radius: 8px; top: -1px; }
QTabBar::tab { background: #0b111c; padding: 8px 16px; border: 1px solid #1a2b45; border-bottom: none;
    border-top-left-radius: 8px; border-top-right-radius: 8px; }
QTabBar::tab:selected { background: #12304d; color: #e8fbff; }
QTableWidget { background: #0a111d; border: 1px solid #1d3050; border-radius: 8px; gridline-color: #14233a;
    selection-background-color: #12304d; }
QHeaderView::section { background: #0d1522; border: none; border-bottom: 1px solid #1d3050; padding: 6px; color: #9fc4ee; }
QCheckBox { spacing: 8px; padding: 3px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #22385a; border-radius: 4px; background: #0a111d; }
QCheckBox::indicator:checked { background: #19e3ff; }
QToolTip { background: #0d1522; color: #d6e4f5; border: 1px solid #19e3ff; }
QMenu { background: #0d1522; border: 1px solid #22385a; }
QMenu::item:selected { background: #12405a; }
"""
