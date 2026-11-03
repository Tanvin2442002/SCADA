"""ISA-101 design system (SPEC §2, §5.4) — dark neutral "high-performance" HMI.

Principle: the screen is calm, flat slate grey during normal operation. Colour
is spent ONLY on abnormal states so the eye goes straight to what is wrong.
Normal values are bright neutral text; nothing decorative is coloured. No
gradients, no 3D, no browser chrome. One shared vocabulary for every screen.
"""

# -- Neutral base (normal = calm) --------------------------------------------
BG = "#15191d"          # desk / window background
PANEL = "#1d2227"       # card surface
PANEL_HI = "#242a30"    # inset well / hover
HEADER = "#2b3239"      # header strips, pressed
GRID = "#323a42"        # borders / gridlines
GRID_SOFT = "#272e35"   # faint separators
TEXT = "#e8ecef"        # primary text / normal live value
TEXT_MUTED = "#98a2ac"  # secondary text / captions
TEXT_FAINT = "#5f6973"  # tertiary / no-data
STEEL = "#7d8790"       # neutral machine graphics
STEEL_HI = "#b9c2ca"    # neutral graphic highlight (blades, needles)

# -- Abnormal states ONLY (tuned for a dark ground) ---------------------------
HIGH = "#e5484d"        # priority-1 / high alarm (red)
MED = "#f0a432"         # priority-2 / medium (amber)
LOW = "#d9c34a"         # priority-3 / low (yellow)
STALE = "#a8925a"       # stale / frozen data (olive)
GOOD = "#46b98a"        # sparing confirm accent (live/matched)
SECURITY = "#b07ad6"    # security event (purple) — e.g. alarms disabled

PRIORITY_COLOR = {1: HIGH, 2: MED, 3: LOW}
PRIORITY_NAME = {1: "HIGH", 2: "MED", 3: "LOW"}

LEVEL_COLOR = {
    "normal": TEXT, "high": HIGH, "med": MED, "low": LOW, "stale": STALE,
    "nodata": TEXT_FAINT, "ok": GOOD, "security": SECURITY,
}

NODATA = "—"
MONO_FAMILY = "DejaVu Sans Mono"
SANS_FAMILY = "Lato"
MONO = f"'{MONO_FAMILY}','Consolas',monospace"
SANS = f"'{SANS_FAMILY}','Noto Sans','DejaVu Sans','Segoe UI',sans-serif"

APP_QSS = f"""
* {{ font-family: {SANS}; }}
QWidget {{ background: {BG}; color: {TEXT}; font-size: 13px; }}
QMainWindow, QStackedWidget {{ background: {BG}; }}
QToolTip {{ background: {HEADER}; color: {TEXT}; border: 1px solid {GRID};
    padding: 6px; }}

QLabel#h1 {{ font-size: 17px; font-weight: 800; letter-spacing: 2px; }}
QLabel#brand {{ font-size: 15px; font-weight: 900; letter-spacing: 3px;
    background: transparent; }}
QLabel#brandSub {{ font-size: 10px; color: {TEXT_MUTED}; letter-spacing: 2px;
    background: transparent; }}
QLabel#clock {{ font-family: {MONO}; font-size: 15px; font-weight: 700;
    color: {TEXT}; background: transparent; }}
QLabel#sectionHeader {{ background: transparent; color: {TEXT_MUTED};
    padding: 2px 2px 6px 2px; font-size: 11px; font-weight: 800;
    letter-spacing: 2px; }}
QLabel#cardTitle {{ background: transparent; color: {TEXT_MUTED};
    font-size: 11px; font-weight: 800; letter-spacing: 2px; }}
QLabel#label {{ color: {TEXT_MUTED}; font-size: 11px; letter-spacing: 0.5px;
    background: transparent; }}

QFrame#panel {{ background: {PANEL}; border: 1px solid {GRID_SOFT};
    border-radius: 10px; }}
QFrame#panel QWidget {{ background: transparent; }}
QFrame#well {{ background: {PANEL}; border: 1px solid {GRID_SOFT};
    border-radius: 10px; }}
QFrame#well QLabel {{ background: transparent; }}
QWidget#topbar {{ background: {PANEL}; border-bottom: 1px solid {GRID_SOFT}; }}
QWidget#topbar QWidget {{ background: transparent; }}

QPushButton {{ background: {PANEL_HI}; border: 1px solid {GRID};
    border-radius: 7px; padding: 8px 16px; font-weight: 700; color: {TEXT}; }}
QPushButton:hover {{ background: {HEADER}; border-color: #44505b; }}
QPushButton:pressed {{ background: {GRID}; }}
QPushButton:disabled {{ color: {TEXT_FAINT}; border-color: {GRID_SOFT}; }}

QPushButton#nav {{ background: transparent; border: 0; border-radius: 0;
    border-bottom: 2px solid transparent; padding: 14px 16px 12px 16px;
    font-weight: 800; letter-spacing: 1.5px; color: {TEXT_MUTED}; font-size: 12px; }}
QPushButton#nav:hover {{ color: {TEXT}; }}
QPushButton#nav:checked {{ color: {TEXT}; border-bottom: 2px solid {TEXT}; }}

QTableWidget {{ background: {PANEL}; gridline-color: {GRID_SOFT};
    border: 1px solid {GRID_SOFT}; border-radius: 8px;
    selection-background-color: {HEADER}; selection-color: {TEXT}; }}
QHeaderView {{ background: {PANEL}; }}
QHeaderView::section {{ background: {PANEL}; color: {TEXT_MUTED};
    padding: 8px 8px; border: 0; border-bottom: 1px solid {GRID};
    font-weight: 800; font-size: 11px; letter-spacing: 1px; }}
QTableWidget::item {{ padding: 4px 8px; border-bottom: 1px solid {GRID_SOFT}; }}
QTableCornerButton::section {{ background: {PANEL}; border: 0; }}

QTabWidget::pane {{ border: 0; }}
QTabBar::tab {{ background: transparent; color: {TEXT_MUTED}; padding: 8px 16px;
    border-bottom: 2px solid transparent; font-weight: 800; letter-spacing: 1px; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {TEXT}; }}

QMessageBox {{ background: {PANEL}; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {GRID}; min-height: 24px;
    border-radius: 4px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {GRID}; min-width: 24px;
    border-radius: 4px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
"""


def font(family: str = SANS_FAMILY, size: float = 10, bold: bool = False,
         weight: int | None = None):
    """QFont factory so painted widgets share the stylesheet's typography."""
    from PySide6.QtGui import QFont
    f = QFont(family)
    f.setPointSizeF(size)
    if weight is not None:
        f.setWeight(QFont.Weight(weight))
    elif bold:
        f.setBold(True)
    return f
