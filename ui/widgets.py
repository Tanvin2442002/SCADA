"""Reusable ISA-101 widgets so every screen shares one visual language."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame, QLabel, QVBoxLayout, QHBoxLayout, QWidget, QSizePolicy,
)

from ui import style


class Panel(QFrame):
    """A rounded card with an optional title row (title left, extras right)."""

    def __init__(self, title: str | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("panel")
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(16, 14, 16, 16)
        self._lay.setSpacing(10)
        self.title_row = QHBoxLayout()
        self.title_row.setSpacing(8)
        if title:
            h = QLabel(title.upper())
            h.setObjectName("cardTitle")
            self.title_row.addWidget(h)
            self.title_row.addStretch(1)
            self._lay.addLayout(self.title_row)
        self.body = QWidget()
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 0, 0, 0)
        self.body_lay.setSpacing(10)
        self._lay.addWidget(self.body, 1)

    def add(self, w, stretch: int = 0):
        self.body_lay.addWidget(w, stretch)
        return w


_PILL = {
    "normal":   (style.PANEL_HI, style.TEXT_MUTED, style.GRID),
    "ok":       ("#173329", style.GOOD, "#24543f"),
    "high":     (style.HIGH, "#ffffff", style.HIGH),
    "med":      (style.MED, "#1a1205", style.MED),
    "low":      (style.LOW, "#1a1705", style.LOW),
    "stale":    (style.STALE, "#16130a", style.STALE),
    "security": (style.SECURITY, "#ffffff", style.SECURITY),
}


class StatusPill(QLabel):
    """Compact rounded state chip. Neutral when normal; coloured only when
    abnormal. `blink=True` flashes it (ISA-18.2: unacknowledged alarms)."""

    def __init__(self, text="—", parent=None):
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumWidth(84)
        self.setFixedHeight(26)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self._level = "normal"
        self._blink_on = True
        self._blink = QTimer(self)
        self._blink.timeout.connect(self._toggle)
        self.set_state(text, "normal")

    def set_state(self, text: str, level: str, blink: bool = False):
        self.setText(text)
        self._level = level
        if blink and not self._blink.isActive():
            self._blink.start(550)
        elif not blink and self._blink.isActive():
            self._blink.stop()
            self._blink_on = True
        self._paint()

    def _toggle(self):
        self._blink_on = not self._blink_on
        self._paint()

    def _paint(self):
        bg, fg, bd = _PILL.get(self._level, _PILL["normal"])
        if not self._blink_on:
            bg, fg = style.PANEL_HI, bd
        self.setStyleSheet(
            f"background:{bg}; color:{fg}; border:1px solid {bd};"
            f"border-radius:13px; padding:2px 12px; font-weight:800;"
            f"font-size:11px; letter-spacing:1px;")


class StatTile(QFrame):
    """A labelled value card: small caption, large value, optional sub-line.
    A thin left rule lights up in the state colour only when abnormal."""

    def __init__(self, caption: str, parent=None, size: int = 28):
        super().__init__(parent)
        self.setObjectName("well")
        self._size = size
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.rule = QFrame()
        self.rule.setFixedWidth(4)
        outer.addWidget(self.rule)
        inner = QVBoxLayout()
        inner.setContentsMargins(14, 12, 14, 12)
        inner.setSpacing(2)
        outer.addLayout(inner, 1)
        self.caption = QLabel(caption.upper())
        self.caption.setObjectName("cardTitle")
        self.value = QLabel(style.NODATA)
        self.sub = QLabel("")
        self.sub.setObjectName("label")
        inner.addWidget(self.caption)
        inner.addWidget(self.value)
        inner.addWidget(self.sub)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.set_value(style.NODATA, "nodata")

    def set_value(self, text: str, level: str = "normal", sub: str | None = None):
        self.value.setText(text)
        # "ok" stays neutral on big numbers: colour is for abnormal (ISA-101)
        colour = style.TEXT if level == "ok" else style.LEVEL_COLOR.get(level, style.TEXT)
        self.value.setStyleSheet(
            f"font-family:{style.MONO}; font-size:{self._size}px; font-weight:700;"
            f"color:{colour}; background:transparent;")
        abnormal = level in ("high", "med", "low", "stale", "security")
        self.rule.setStyleSheet(
            f"background:{colour if abnormal else 'transparent'};"
            f"border-top-left-radius:10px; border-bottom-left-radius:10px;")
        if sub is not None:
            self.sub.setText(sub)


class Dot(QLabel):
    """Small status dot for lists."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(10, 10)
        self.set_level("nodata")

    def set_level(self, level: str):
        c = style.LEVEL_COLOR.get(level, style.TEXT_FAINT)
        if level == "normal":
            c = style.STEEL
        self.setStyleSheet(f"background:{c}; border-radius:5px;")


def hline():
    f = QFrame(); f.setFixedHeight(1)
    f.setStyleSheet(f"background:{style.GRID_SOFT};")
    return f
