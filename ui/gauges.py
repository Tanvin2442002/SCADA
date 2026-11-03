"""Analog panel meters (ammeter / voltmeter) — custom-painted (SPEC §5.4).

Flat dial: neutral track, labelled major/minor ticks, a value arc and an
eased needle, with a large digital readout. Colour appears only when the value
enters a warn/alarm band (ISA-101). Optional setpoint markers (e.g. the
selector knob's 12/15/24 V positions) are drawn as notches; the active one is
highlighted. A gauge with no configured source shows NO SENSOR rather than a
fabricated value (SPEC §2 — no fake data).
"""
from __future__ import annotations
import math

from PySide6.QtCore import Qt, QRectF, QPointF, QTimer
from PySide6.QtGui import QPainter, QColor, QPen, QBrush, QPainterPath
from PySide6.QtWidgets import QWidget

from ui import style

START_DEG = 210.0   # value-min angle (lower-left)
SWEEP_DEG = 240.0   # clockwise, over the top, to lower-right (value-max)


class AnalogGauge(QWidget):
    def __init__(self, title: str, unit: str, vmin: float, vmax: float,
                 warn: float | None = None, alarm: float | None = None,
                 major: float | None = None, minor: float | None = None,
                 markers: list[tuple[float, str]] | None = None,
                 decimals: int = 0, parent=None):
        super().__init__(parent)
        self.title = title
        self.unit = unit
        self.vmin, self.vmax = float(vmin), float(vmax)
        self.warn, self.alarm = warn, alarm
        span = self.vmax - self.vmin
        self.major = major or span / 5
        self.minor = minor or self.major / 5
        self.markers = markers or []
        self.decimals = decimals
        self._value: float | None = None
        self._shown = self.vmin          # eased needle position
        self._level = "nodata"
        self._has_source = True
        self._target: float | None = None
        self._target_label = ""
        self._sub = ""
        self._note = ""                  # neutral chip, e.g. "FROM RELAY"
        self.setMinimumSize(260, 250)
        self._anim = QTimer(self)
        self._anim.timeout.connect(self._step)
        self._anim.start(16)

    # -- state in ------------------------------------------------------------
    def set_value(self, value: float | None, level: str | None = None):
        self._value = None if value is None else float(value)
        if level is not None:
            self._level = level
        elif self._value is None:
            self._level = "nodata"
        elif self.alarm is not None and self._value >= self.alarm:
            self._level = "high"
        elif self.warn is not None and self._value >= self.warn:
            self._level = "med"
        else:
            self._level = "normal"
        self.update()

    def set_target(self, value: float | None, label: str = ""):
        """Highlight a setpoint (e.g. the voltage the knob is set to)."""
        self._target = value
        self._target_label = label
        self.update()

    def set_sub(self, text: str):
        self._sub = text
        self.update()

    def set_note(self, text: str):
        """Neutral chip naming where a value comes from (e.g. FROM RELAY)."""
        self._note = text
        self.update()

    def set_no_source(self, hint: str = ""):
        self._has_source = False
        self._sub = hint
        self.update()

    def set_has_source(self, yes: bool = True):
        self._has_source = yes
        self.update()

    def _step(self):
        goal = self._value if (self._has_source and self._value is not None) else self.vmin
        d = goal - self._shown
        if abs(d) < (self.vmax - self.vmin) * 0.0005:
            if self._shown != goal:
                self._shown = goal
                self.update()
            return
        self._shown += d * 0.14
        self.update()

    # -- geometry helpers ----------------------------------------------------
    def _frac(self, v: float) -> float:
        if self.vmax == self.vmin:
            return 0.0
        return max(0.0, min(1.0, (v - self.vmin) / (self.vmax - self.vmin)))

    def _deg(self, f: float) -> float:
        return START_DEG - f * SWEEP_DEG

    def _pt(self, cx, cy, r, f):
        a = math.radians(self._deg(f))
        return QPointF(cx + r * math.cos(a), cy - r * math.sin(a))

    def _arc(self, p, cx, cy, r, f0, f1, pen):
        rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
        p.setPen(pen)
        p.drawArc(rect, int(self._deg(f0) * 16), int(-(f1 - f0) * SWEEP_DEG * 16))

    # -- paint ---------------------------------------------------------------
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()

        # card
        card = QPainterPath()
        card.addRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 10, 10)
        p.fillPath(card, QColor(style.PANEL))
        p.setPen(QPen(QColor(style.GRID_SOFT), 1))
        p.drawPath(card)

        # title
        p.setPen(QColor(style.TEXT_MUTED))
        p.setFont(style.font(size=8.5, weight=800))
        p.drawText(QRectF(16, 12, w - 32, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   self.title.upper())

        live = self._has_source and self._value is not None
        lvl_col = QColor(style.LEVEL_COLOR.get(self._level, style.TEXT))

        # status chip, top-right
        chip_txt, chip_col = self._chip()
        if chip_txt:
            p.setFont(style.font(size=7.5, weight=800))
            tw = p.fontMetrics().horizontalAdvance(chip_txt) + 18
            chip = QRectF(w - 16 - tw, 11, tw, 20)
            p.setPen(Qt.NoPen)
            bg = QColor(chip_col); bg.setAlpha(40)
            p.setBrush(bg)
            p.drawRoundedRect(chip, 10, 10)
            p.setPen(QColor(chip_col))
            p.drawText(chip, Qt.AlignCenter, chip_txt)

        cx = w / 2
        top_pad = 62 if self.markers else 44
        r = min(w * 0.34, (h - top_pad - 24) / 1.5)
        cy = top_pad + r
        track_w = max(6.0, r * 0.07)

        # track
        self._arc(p, cx, cy, r, 0, 1, QPen(QColor(style.HEADER), track_w,
                                          Qt.SolidLine, Qt.FlatCap))
        # warn / alarm zones on the outer edge
        zr = r + track_w * 0.5 + 4
        if self.warn is not None:
            f_end = self._frac(self.alarm) if self.alarm is not None else 1.0
            self._arc(p, cx, cy, zr, self._frac(self.warn), f_end,
                      QPen(QColor(style.MED), 3, Qt.SolidLine, Qt.FlatCap))
        if self.alarm is not None:
            self._arc(p, cx, cy, zr, self._frac(self.alarm), 1.0,
                      QPen(QColor(style.HIGH), 3, Qt.SolidLine, Qt.FlatCap))

        # value arc
        if live:
            fcol = QColor(style.STEEL_HI) if self._level == "normal" else lvl_col
            self._arc(p, cx, cy, r, 0, self._frac(self._shown),
                      QPen(fcol, track_w, Qt.SolidLine, Qt.FlatCap))

        # ticks + labels
        ri = r - track_w * 0.5 - 4
        n_minor = int(round((self.vmax - self.vmin) / self.minor))
        for i in range(n_minor + 1):
            v = self.vmin + i * self.minor
            f = self._frac(v)
            is_major = abs((v - self.vmin) / self.major - round((v - self.vmin) / self.major)) < 1e-6
            ln = 9 if is_major else 4
            p.setPen(QPen(QColor(style.TEXT_MUTED if is_major else style.TEXT_FAINT),
                          1.6 if is_major else 1))
            p.drawLine(self._pt(cx, cy, ri, f), self._pt(cx, cy, ri - ln, f))
            if is_major and not any(abs(mv - v) < 1e-6 for mv, _ in self.markers):
                p.setFont(style.font(style.MONO_FAMILY, 7.5))
                p.setPen(QColor(style.TEXT_MUTED))
                c = self._pt(cx, cy, ri - 22, f)
                p.drawText(QRectF(c.x() - 20, c.y() - 8, 40, 16), Qt.AlignCenter,
                           f"{v:g}")

        # setpoint markers (e.g. 12/15/24 V)
        for mv, mlabel in self.markers:
            f = self._frac(mv)
            active = self._target is not None and abs(self._target - mv) < 1e-6
            col = QColor(style.TEXT if active else style.TEXT_MUTED)
            p.setPen(QPen(col, 3 if active else 2, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(self._pt(cx, cy, r + track_w * 0.5 + 2, f),
                       self._pt(cx, cy, r - track_w * 0.5 - 2, f))
            p.setFont(style.font(size=7.5, weight=900 if active else 700))
            p.setPen(col)
            c = self._pt(cx, cy, r + track_w * 0.5 + 20, f)
            box = QRectF(c.x() - 24, c.y() - 10, 48, 20)
            if active:
                p.setBrush(QColor(style.HEADER))
                p.setPen(QPen(col, 1.2))
                p.drawRoundedRect(box, 10, 10)
                p.setPen(col)
            p.drawText(box, Qt.AlignCenter, mlabel)

        # needle
        if live:
            ncol = QColor(style.TEXT) if self._level == "normal" else lvl_col
            self._needle(p, cx, cy, ri - 14, self._frac(self._shown), ncol)
        else:
            p.setPen(Qt.NoPen); p.setBrush(QColor(style.HEADER))
            p.drawEllipse(QPointF(cx, cy), 7, 7)

        # digital readout
        if live:
            txt = f"{self._shown:.{self.decimals}f}"
            vcol = QColor(style.TEXT) if self._level == "normal" else lvl_col
        elif not self._has_source:
            txt, vcol = "NO SENSOR", QColor(style.TEXT_FAINT)
        else:
            txt, vcol = style.NODATA, QColor(style.TEXT_FAINT)
        big = 24 if live else 14
        p.setFont(style.font(style.MONO_FAMILY, big, bold=True))
        p.setPen(vcol)
        ry = cy + r * 0.22
        p.drawText(QRectF(0, ry, w, big * 1.7), Qt.AlignHCenter | Qt.AlignTop, txt)
        p.setFont(style.font(size=8.5, weight=700))
        p.setPen(QColor(style.TEXT_MUTED))
        under = self.unit if live else ""
        if self._sub:
            under = f"{under}   ·   {self._sub}" if under else self._sub
        p.drawText(QRectF(8, ry + big * 1.7, w - 16, 18),
                   Qt.AlignHCenter | Qt.AlignTop, under)
        p.end()

    def _chip(self) -> tuple[str, str]:
        if not self._has_source:
            return "", ""
        if self._value is None:
            return "NO DATA", style.TEXT_FAINT
        return {"high": ("ALARM", style.HIGH), "med": ("WARNING", style.MED),
                "stale": ("STALE", style.STALE)}.get(
                    self._level, (self._note, style.TEXT_MUTED) if self._note else ("", ""))

    def _needle(self, p, cx, cy, length, f, color):
        a = math.radians(self._deg(f))
        tip = QPointF(cx + length * math.cos(a), cy - length * math.sin(a))
        back = QPointF(cx - 12 * math.cos(a), cy + 12 * math.sin(a))
        perp = (math.sin(a) * 3.2, math.cos(a) * 3.2)
        poly = [tip,
                QPointF(cx + perp[0], cy + perp[1]),
                back,
                QPointF(cx - perp[0], cy - perp[1])]
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(color))
        p.drawPolygon(poly)
        p.setBrush(QBrush(QColor(style.PANEL)))
        p.setPen(QPen(color, 2.5))
        p.drawEllipse(QPointF(cx, cy), 7, 7)
