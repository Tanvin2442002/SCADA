"""Operator control panel (SPEC §5.4) — GUI-first control, no Modbus addresses.
Every action maps to a named, write-whitelisted command and is audited through
PollerManager.submit_write. Destructive actions (hard-stop) confirm first.

Controls:
  * Supply selector knob    -> P1_SPEED_CMD   (OFF / 12 V / 15 V / 24 V).
    The knob ALWAYS mirrors the real selector position read from PLC1
    (%MW0 SPEED1/2/3). Turning it from the GUI needs a PLC speed register; until
    config.SPEED_CMD_REGISTER is set the knob is view-only.
  * Turbine Hard-Stop       -> P1_HSTP_TRIGGER (%MW3, exists today)
  * Overcurrent Alarm Reset -> P2_RES_HMI      (%M1)
"""
from __future__ import annotations
import math
from typing import Callable

from PySide6.QtCore import Qt, QRectF, QPointF, QTimer, Signal
from PySide6.QtGui import QPainter, QColor, QPen, QBrush
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QMessageBox,
)

import config
import tags as tagmod
from core.drive import selector_level, relay_level, hold_reason  # noqa: F401 (re-export)
from ui import style
from ui.widgets import Panel

# knob detent angles, degrees clockwise from 12 o'clock
DETENT_DEG = {0: -100.0, 1: -35.0, 2: 35.0, 3: 100.0}


class RotaryKnob(QWidget):
    """Painted 4-position rotary selector. Pointer = the PLC's actual position
    (eased). A requested-but-not-yet-confirmed position shows as an outline."""

    requested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(180, 150)
        self.setMouseTracking(True)
        self._actual: int | None = None
        self._pending: int | None = None
        self._writable = False
        self._hover: int | None = None
        self._deg = DETENT_DEG[0]
        self._anim = QTimer(self)
        self._anim.timeout.connect(self._step)
        self._anim.start(16)

    def set_actual(self, level: int | None):
        self._actual = level
        if level is not None and level == self._pending:
            self._pending = None
        self.update()

    def set_pending(self, level: int | None):
        self._pending = level
        self.update()

    def set_writable(self, yes: bool):
        self._writable = yes
        self.setCursor(Qt.PointingHandCursor if yes else Qt.ArrowCursor)
        self.update()

    def _step(self):
        goal = DETENT_DEG[self._actual if self._actual is not None else 0]
        d = goal - self._deg
        if abs(d) < 0.05:
            if self._deg != goal:
                self._deg = goal; self.update()
            return
        self._deg += d * 0.16
        self.update()

    # geometry
    def _geom(self):
        w, h = self.width(), self.height()
        cx, cy = w / 2, h * 0.58
        r = min(w * 0.22, h * 0.30)
        return cx, cy, r

    @staticmethod
    def _at(cx, cy, r, deg):
        a = math.radians(deg)
        return QPointF(cx + r * math.sin(a), cy - r * math.cos(a))

    def _hit(self, pos) -> int | None:
        cx, cy, r = self._geom()
        for lvl, deg in DETENT_DEG.items():
            c = self._at(cx, cy, r + 30, deg)
            if (pos.x() - c.x()) ** 2 + (pos.y() - c.y()) ** 2 < 26 ** 2:
                return lvl
        # clicking the knob body: pick the detent nearest the pointer angle
        dx, dy = pos.x() - cx, pos.y() - cy
        if dx * dx + dy * dy < r * r:
            deg = math.degrees(math.atan2(dx, -dy))
            return min(DETENT_DEG, key=lambda k: abs(DETENT_DEG[k] - deg))
        return None

    def mouseMoveEvent(self, e):
        hv = self._hit(e.position()) if self._writable else None
        if hv != self._hover:
            self._hover = hv; self.update()

    def leaveEvent(self, _e):
        self._hover = None; self.update()

    def mousePressEvent(self, e):
        if not self._writable or e.button() != Qt.LeftButton:
            return
        lvl = self._hit(e.position())
        if lvl is not None and lvl != self._actual:
            self.requested.emit(lvl)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        cx, cy, r = self._geom()

        # detent marks + labels
        for lvl, deg in DETENT_DEG.items():
            active = lvl == self._actual
            pending = lvl == self._pending
            hover = lvl == self._hover
            col = QColor(style.TEXT if (active or hover) else style.TEXT_FAINT)
            if pending:
                col = QColor(style.TEXT_MUTED)
            p.setPen(QPen(col, 3 if active else 2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(self._at(cx, cy, r + 6, deg), self._at(cx, cy, r + 13, deg))
            c = self._at(cx, cy, r + 30, deg)
            box = QRectF(c.x() - 24, c.y() - 12, 48, 24)
            if active or pending or hover:
                p.setPen(QPen(col, 1.2, Qt.DashLine if pending else Qt.SolidLine))
                p.setBrush(QColor(style.HEADER) if active else Qt.NoBrush)
                p.drawRoundedRect(box, 12, 12)
            p.setPen(col)
            p.setFont(style.font(size=9, weight=900 if active else 700))
            p.drawText(box, Qt.AlignCenter, config.SELECTOR_LABELS[lvl])

        # knob body: flat disc with grip notches
        p.setPen(QPen(QColor(style.GRID), 1.5))
        p.setBrush(QBrush(QColor(style.HEADER)))
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.setBrush(QBrush(QColor(style.PANEL_HI)))
        p.drawEllipse(QPointF(cx, cy), r * 0.78, r * 0.78)
        p.setPen(QPen(QColor(style.GRID), 1.2))
        for i in range(24):
            deg = self._deg + i * 15
            p.drawLine(self._at(cx, cy, r * 0.84, deg), self._at(cx, cy, r * 0.96, deg))

        # pointer bar
        known = self._actual is not None
        pcol = QColor(style.TEXT if known else style.TEXT_FAINT)
        p.setPen(QPen(pcol, 5, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(self._at(cx, cy, r * 0.18, self._deg), self._at(cx, cy, r * 0.70, self._deg))
        p.setPen(Qt.NoPen); p.setBrush(pcol)
        p.drawEllipse(self._at(cx, cy, r * 0.70, self._deg), 4, 4)
        p.end()


class ControlPanel(QWidget):
    def __init__(self, submit_write: Callable[..., bool],
                 get_role: Callable[[], str], parent=None):
        super().__init__(parent)
        self._submit = submit_write
        self._get_role = get_role
        self._hard_stopped = False
        self._has_speed = "P1_SPEED_CMD" in tagmod.TAGS_BY_NAME

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        # --- supply selector card ---
        sel = Panel("Supply Selector")
        self.mode_chip = QLabel("VIEW ONLY" if not self._has_speed else "GUI CONTROL")
        self.mode_chip.setObjectName("label")
        self.mode_chip.setToolTip(
            "The knob always shows the real selector position read from PLC1.\n"
            "Turning it from the screen needs a speed-request register in PLC1 "
            "(config.SPEED_CMD_REGISTER)." if not self._has_speed else
            "Click a position to command it. Audited.")
        sel.title_row.addWidget(self.mode_chip)
        row = QHBoxLayout(); row.setSpacing(6)
        self.knob = RotaryKnob()
        self.knob.set_writable(self._has_speed)
        self.knob.requested.connect(self._set_speed)
        row.addWidget(self.knob, 5)
        read = QVBoxLayout(); read.setSpacing(0)
        read.addStretch(1)
        cap = QLabel("KNOB AT"); cap.setObjectName("cardTitle")
        self.sel_value = QLabel(style.NODATA)
        self.sel_sub = QLabel("waiting for PLC1")
        self.sel_sub.setObjectName("label")
        read.addWidget(cap); read.addWidget(self.sel_value); read.addWidget(self.sel_sub)
        read.addStretch(1)
        row.addLayout(read, 3)
        sel.body_lay.addLayout(row)
        self._set_sel_text(None)
        root.addWidget(sel)

        # --- commands card ---
        cmd = Panel("Commands")
        self.hardstop_btn = QPushButton()
        self.hardstop_btn.setMinimumHeight(48)
        self.hardstop_btn.setCursor(Qt.PointingHandCursor)
        self.hardstop_btn.clicked.connect(self._toggle_hardstop)
        self.hardstop_btn.setToolTip("Forces the turbine drive to stop (PLC1 %MW3). "
                                     "The overcurrent interlock may also engage it.")
        self._style_hardstop()
        cmd.add(self.hardstop_btn)
        self.reset_btn = QPushButton("↺   RESET OVERCURRENT ALARM")
        self.reset_btn.setMinimumHeight(40)
        self.reset_btn.setCursor(Qt.PointingHandCursor)
        self.reset_btn.setToolTip("Clears the latched overcurrent alarm (PLC2 %M1).")
        self.reset_btn.clicked.connect(self._reset)
        cmd.add(self.reset_btn)
        root.addWidget(cmd)

    # -- helpers --------------------------------------------------------------
    def _set_sel_text(self, lvl: int | None, relay: int | None = None,
                      reason: str = ""):
        sub_col = style.TEXT_MUTED
        if lvl is None:
            txt, col, sub = style.NODATA, style.TEXT_FAINT, "no data from PLC1"
        else:
            txt = config.SELECTOR_LABELS[lvl]
            col = style.TEXT
            if relay is None:
                sub = "relay state unknown"
            elif lvl and relay == lvl:
                sub = f"relay {config.RELAY_NAMES[relay]} closed\n{txt} supply on turbine"
            elif lvl and relay == 0:
                sub = f"relay held open\n{reason}"
                sub_col = style.MED
            elif relay:
                sub = f"relay {config.RELAY_NAMES[relay]} closed\n(knob mismatch)"
                sub_col = style.MED
            else:
                sub = "all relays open"
        self.sel_value.setText(txt)
        self.sel_value.setStyleSheet(
            f"font-family:{style.MONO}; font-size:34px; font-weight:700; color:{col};")
        self.sel_sub.setText(sub)
        self.sel_sub.setStyleSheet(f"color:{sub_col}; font-size:11px; font-weight:"
                                   f"{'800' if sub_col != style.TEXT_MUTED else '400'};")

    def _style_hardstop(self):
        if self._hard_stopped:
            self.hardstop_btn.setText("RELEASE HARD-STOP")
            self.hardstop_btn.setStyleSheet(
                f"QPushButton {{ background:{style.HIGH}; color:#fff; font-weight:900;"
                f" letter-spacing:1.5px; border:1px solid {style.HIGH}; border-radius:8px; }}"
                f"QPushButton:hover {{ background:#f05a5f; }}")
        else:
            self.hardstop_btn.setText("■   ENGAGE HARD-STOP")
            self.hardstop_btn.setStyleSheet(
                f"QPushButton {{ background:transparent; color:{style.HIGH};"
                f" font-weight:900; letter-spacing:1.5px;"
                f" border:1.5px solid {style.HIGH}; border-radius:8px; }}"
                f"QPushButton:hover {{ background:#2a1719; }}")

    # -- actions --------------------------------------------------------------
    def _confirm(self, title: str, text: str) -> bool:
        """Modal yes/no confirm. Afterwards force a full repaint of the whole
        window: on Windows the static (non-animated) widgets can be left blank
        after a modal dialog until the window is resized — this repaints them
        immediately so the UI never looks broken post-confirm."""
        answer = QMessageBox.question(
            self, title, text, QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        top = self.window()
        if top is not None:
            top.repaint()
        return answer == QMessageBox.Yes

    def _set_speed(self, level: int):
        if not self._has_speed:
            return
        label = config.SELECTOR_LABELS[level]
        if not self._confirm("Change supply selector",
                             f"Set the supply selector to {label}?"):
            return
        if self._submit("P1_SPEED_CMD", level, self._get_role(), "operator"):
            self.knob.set_pending(level)

    def _toggle_hardstop(self):
        want = not self._hard_stopped
        verb = "ENGAGE" if want else "RELEASE"
        if not self._confirm(f"{verb} Hard-Stop",
                            f"{verb} the turbine hard-stop now?"):
            return
        ok = self._submit("P1_HSTP_TRIGGER", 1 if want else 0,
                          self._get_role(), "operator")
        if ok:
            self._hard_stopped = want
            self._style_hardstop()

    def _reset(self):
        self._submit("P2_RES_HMI", True, self._get_role(), "operator")

    # reflect actual PLC state from readings (truth feed)
    def reflect_state(self, readings: dict):
        hstp = readings.get("P1_HSTP")
        if hstp is not None and hstp.value is not None:
            self._hard_stopped = bool(hstp.value)
            self._style_hardstop()
        lvl = selector_level(readings)
        self.knob.set_actual(lvl)
        self._set_sel_text(lvl, relay_level(readings), hold_reason(readings))
