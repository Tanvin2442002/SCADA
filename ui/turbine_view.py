"""Level-2 turbine graphic (SPEC §5.4). Custom-painted, ISA-101.

Top: the turbine. Its rotor speed follows the supply PLC1 has actually switched
in (relay closed), not the knob, so a held-off drive visibly coasts to a stop.
Bottom: the real power path — three supplies (12 / 15 / 24 V), each behind a
relay (K1/K2/K3) driven by a PLC1 24 V output (ND1-3), feeding one bus into the
turbine. The closed path is drawn bright with flowing current; everything else
stays dim grey. Colour appears only for abnormal states (hard-stop, held-open
relay, stale data, comm loss).

Driven purely by Readings handed to `update_state()` — no Modbus here.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QPointF, QRectF
from PySide6.QtGui import QPainter, QColor, QPen, QBrush, QPolygonF, QPainterPath
from PySide6.QtWidgets import QWidget

import config
from core.drive import selector_level, relay_level, hold_reason
from core.reading import Quality
from ui import style

# Rotor angular velocity (deg per frame @ ~60fps) per supply level, made
# directly proportional to the supply VOLTAGE so a higher voltage visibly spins
# faster (24 V turns twice as fast as 12 V). Driven by the relay actually closed
# (relay_level), so a held-off drive coasts to a stop.
SPEED_DPS = {lvl: volts * 0.2 for lvl, volts in config.SELECTOR_VOLTS.items()}


class TurbineView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(340, 600)
        self._angle = 0.0
        self._omega = 0.0
        self._knob: int | None = None
        self._relay: int | None = None
        self._reason = ""
        self._fault = None          # None | "HARD STOP" | "STOP" | "STALE" | "COMM LOST"
        self._pv = None
        self._pv_level = "normal"
        self._flow = 0.0            # dash phase of the current-flow animation
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

    # -- state in ------------------------------------------------------------
    def update_state(self, readings: dict):
        st = readings.get("P1_STATUS")
        comm_ok = st is not None and st.quality is not Quality.BAD
        self._knob = selector_level(readings)
        self._relay = relay_level(readings)
        self._reason = hold_reason(readings)

        def on(n):
            r = readings.get(n)
            return r is not None and bool(r.value)

        self._fault = None
        if not comm_ok:
            self._fault = "COMM LOST"
        elif on("P1_HSTP"):
            self._fault = "HARD STOP"
        elif on("P1_SIGF"):
            self._fault = "STALE"
        elif on("P1_STOP"):
            self._fault = "STOP"

        pv = readings.get("P2_PV")
        if pv is not None and pv.value is not None and pv.quality is not Quality.BAD:
            self._pv = float(pv.value)
            self._pv_level = ("high" if self._pv >= config.CURRENT_ALARM else
                              "med" if self._pv >= config.CURRENT_WARN else "normal")
            if pv.quality is Quality.STALE:
                self._pv_level = "stale"
        else:
            self._pv = None
        self.update()

    @property
    def _held(self) -> bool:
        """Knob asks for a supply but PLC1 keeps every relay open."""
        return bool(self._knob) and self._relay == 0

    def _tick(self):
        lvl = self._relay or 0
        goal = 0.0 if self._fault is not None else SPEED_DPS[lvl]
        self._omega += (goal - self._omega) * 0.04       # spin up / coast down
        if abs(self._omega) < 0.01 and goal == 0.0:
            self._omega = 0.0
        self._angle = (self._angle + self._omega) % 360
        if self._relay:
            self._flow = (self._flow + 0.35 + 0.15 * self._relay) % 100
        self.update()

    # -- paint ---------------------------------------------------------------
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()

        card = QPainterPath()
        card.addRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 10, 10)
        p.fillPath(card, QColor(style.PANEL))
        p.setPen(QPen(QColor(style.GRID_SOFT), 1))
        p.drawPath(card)

        faulted = self._fault is not None
        accent = QColor(style.HIGH) if self._fault in ("HARD STOP", "COMM LOST") \
            else QColor(style.STALE) if self._fault == "STALE" \
            else QColor(style.MED) if self._fault == "STOP" else None

        # title + state chip
        p.setPen(QColor(style.TEXT_MUTED))
        p.setFont(style.font(size=8.5, weight=800))
        p.drawText(QRectF(16, 12, w - 32, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   "TURBINE  ·  PLC1")
        if faulted:
            chip, chip_col = self._fault, accent
        elif self._held:
            chip, chip_col = "HELD OFF", QColor(style.MED)
        elif self._relay:
            chip, chip_col = "POWERED", QColor(style.GOOD)
        else:
            chip, chip_col = "IDLE", QColor(style.TEXT_MUTED)
        solid = faulted or self._held
        p.setFont(style.font(size=7.5, weight=800))
        tw = p.fontMetrics().horizontalAdvance(chip) + 20
        cr = QRectF(w - 16 - tw, 11, tw, 20)
        bg = QColor(chip_col); bg.setAlpha(255 if solid else 38)
        p.setPen(Qt.NoPen); p.setBrush(bg)
        p.drawRoundedRect(cr, 10, 10)
        p.setPen(QColor("#15191d") if solid else chip_col)
        p.drawText(cr, Qt.AlignCenter, chip)

        # ---------------- turbine ----------------
        ground_y = h * 0.52
        hub_x = w * 0.5
        blade_len = min(w * 0.36, (ground_y - 50) * 0.5)
        hub_y = 44 + blade_len

        p.setPen(QPen(QColor(style.GRID), 1.5))
        p.drawLine(QPointF(18, ground_y), QPointF(w - 18, ground_y))

        tower = QPolygonF([
            QPointF(hub_x - 13, ground_y), QPointF(hub_x - 5, hub_y),
            QPointF(hub_x + 5, hub_y), QPointF(hub_x + 13, ground_y),
        ])
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(style.STEEL).darker(135)))
        p.drawPolygon(tower)
        p.setBrush(QBrush(QColor(style.STEEL).darker(115)))
        p.drawRoundedRect(QRectF(hub_x - 11, hub_y - 12, 40, 22), 8, 8)

        p.setPen(QPen(QColor(style.GRID_SOFT), 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(hub_x, hub_y), blade_len + 4, blade_len + 4)

        blade_color = accent if (faulted and accent) else QColor(style.STEEL_HI)
        p.save()
        p.translate(hub_x, hub_y)
        p.rotate(self._angle)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(blade_color))
        L = blade_len
        for k in range(3):
            p.save()
            p.rotate(k * 120)
            path = QPainterPath(QPointF(-5, -8))
            path.cubicTo(QPointF(-12, -L * 0.30), QPointF(-6, -L * 0.80), QPointF(0, -L))
            path.cubicTo(QPointF(3, -L * 0.82), QPointF(7, -L * 0.35), QPointF(5, -8))
            path.closeSubpath()
            p.drawPath(path)
            p.restore()
        p.restore()
        p.setBrush(QBrush(QColor(style.PANEL_HI)))
        p.setPen(QPen(blade_color, 2.5))
        p.drawEllipse(QPointF(hub_x, hub_y), 9, 9)
        if faulted and accent:
            pen = QPen(accent, 2.5); pen.setStyle(Qt.DashLine)
            p.setPen(pen); p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(hub_x, hub_y), blade_len + 12, blade_len + 12)

        # ---------------- power path ----------------
        self._power_path(p, w, h, hub_x, ground_y)

        # ---------------- readouts ----------------
        col_w = (w - 32) / 3
        y0 = h - 66
        p.setPen(QPen(QColor(style.GRID_SOFT), 1))
        p.drawLine(QPointF(16, y0 - 10), QPointF(w - 16, y0 - 10))
        knob_txt = style.NODATA if self._knob is None else config.SELECTOR_LABELS[self._knob]
        self._readout(p, QRectF(16, y0, col_w, 56), "KNOB", knob_txt, "selector",
                      QColor(style.TEXT if self._knob is not None else style.TEXT_FAINT))
        if self._relay is None:
            sup_txt, sup_sub, sup_col = style.NODATA, "", QColor(style.TEXT_FAINT)
        elif self._relay:
            sup_txt = config.SELECTOR_LABELS[self._relay]
            sup_sub, sup_col = f"via {config.RELAY_NAMES[self._relay]}", QColor(style.TEXT)
        else:
            sup_txt = "0 V"
            sup_sub = self._reason if self._held else "relays open"
            sup_col = QColor(style.MED if self._held else style.TEXT)
        self._readout(p, QRectF(16 + col_w, y0, col_w, 56), "SUPPLY ON", sup_txt,
                      sup_sub, sup_col)
        pv_txt = style.NODATA if self._pv is None else f"{self._pv:g}"
        pv_col = QColor(style.TEXT_FAINT) if self._pv is None else \
            QColor(style.LEVEL_COLOR.get(self._pv_level, style.TEXT))
        self._readout(p, QRectF(16 + 2 * col_w, y0, col_w, 56), "GEN CURRENT",
                      pv_txt, "raw 0–239", pv_col)
        p.end()

    def _power_path(self, p, w, h, hub_x, ground_y):
        dim = QColor(style.GRID)
        live = QColor(style.TEXT)
        cols = {lvl: 16 + (w - 32) * (i + 0.5) / 3 for i, lvl in enumerate((1, 2, 3))}
        bus_y = ground_y + 40
        ct = bus_y + 32               # contact top terminal
        cb = ct + 40                  # contact bottom terminal
        box_t = cb + 20
        box_h = max(44.0, min(72.0, h - 82 - box_t - 14))

        p.setPen(QColor(style.TEXT_FAINT))
        p.setFont(style.font(size=7, weight=800))
        p.drawText(QRectF(18, ground_y + 6, 120, 14), Qt.AlignLeft, "POWER PATH")

        # base wiring, all dim
        thin = QPen(dim, 2, Qt.SolidLine, Qt.RoundCap)
        p.setPen(thin)
        p.drawLine(QPointF(hub_x, ground_y), QPointF(hub_x, bus_y))
        p.drawLine(QPointF(cols[1], bus_y), QPointF(cols[3], bus_y))
        for x in cols.values():
            p.drawLine(QPointF(x, bus_y), QPointF(x, ct))
            p.drawLine(QPointF(x, cb), QPointF(x, box_t))
        # bus junction dot under the tower
        p.setPen(Qt.NoPen); p.setBrush(dim)
        p.drawEllipse(QPointF(hub_x, bus_y), 3, 3)

        # energised path, with flowing current
        r = self._relay
        if r:
            x = cols[r]
            segs = [(QPointF(x, box_t), QPointF(x, cb)),
                    (QPointF(x, ct), QPointF(x, bus_y)),
                    (QPointF(x, bus_y), QPointF(hub_x, bus_y)),
                    (QPointF(hub_x, bus_y), QPointF(hub_x, ground_y))]
            p.setPen(QPen(QColor(style.STEEL), 2.5, Qt.SolidLine, Qt.RoundCap))
            for a, b in segs:
                if a != b:
                    p.drawLine(a, b)
            flow = QPen(live, 2.5, Qt.CustomDashLine, Qt.FlatCap)
            flow.setDashPattern([2.5, 3.5])
            flow.setDashOffset(-self._flow)
            p.setPen(flow)
            for a, b in segs:
                if a != b:
                    p.drawLine(a, b)
            p.setPen(Qt.NoPen); p.setBrush(live)
            p.drawEllipse(QPointF(hub_x, bus_y), 3.5, 3.5)

        # relays + supplies
        box_w = (w - 32) / 3 - 14
        for lvl, x in cols.items():
            closed = r == lvl
            held = self._held and self._knob == lvl
            col = live if closed else QColor(style.MED) if held else QColor(style.TEXT_FAINT)

            # contact terminals
            p.setPen(QPen(col if (closed or held) else dim, 2))
            p.setBrush(QColor(style.PANEL))
            p.drawEllipse(QPointF(x, ct), 3.5, 3.5)
            p.drawEllipse(QPointF(x, cb), 3.5, 3.5)
            # blade: closed = straight; open = swung out
            p.setPen(QPen(col if (closed or held) else QColor(style.STEEL), 2.5,
                          Qt.SolidLine, Qt.RoundCap))
            tip = QPointF(x, ct + 3.5) if closed else QPointF(x + 15, ct + 2)
            p.drawLine(QPointF(x, cb - 3.5), tip)
            # relay name
            p.setPen(col if (closed or held) else QColor(style.TEXT_MUTED))
            p.setFont(style.font(size=8, weight=900 if closed else 700))
            p.drawText(QRectF(x - 40, ct + 8, 32, 18), Qt.AlignRight | Qt.AlignVCenter,
                       config.RELAY_NAMES[lvl])
            if held:
                p.setFont(style.font(size=6.5, weight=800))
                p.drawText(QRectF(x + 8, cb + 2, 60, 14), Qt.AlignLeft, "HELD")

            # supply box
            box = QRectF(x - box_w / 2, box_t, box_w, box_h)
            pen = QPen(col if (closed or held) else dim, 1.6 if closed else 1.2)
            if held:
                pen.setStyle(Qt.DashLine)
            p.setPen(pen)
            p.setBrush(QColor(style.HEADER) if closed else Qt.NoBrush)
            p.drawRoundedRect(box, 8, 8)
            p.setPen(live if closed else QColor(style.TEXT_MUTED))
            p.setFont(style.font(style.MONO_FAMILY, 13, bold=True))
            p.drawText(QRectF(box.x(), box.y() + 6, box.width(), box_h * 0.55),
                       Qt.AlignCenter, config.SELECTOR_LABELS[lvl])
            p.setPen(QColor(style.TEXT_MUTED if closed else style.TEXT_FAINT))
            p.setFont(style.font(size=6.5, weight=800))
            p.drawText(QRectF(box.x(), box.y() + box_h * 0.58, box.width(), 14),
                       Qt.AlignCenter, f"SUPPLY {lvl}")

    def _readout(self, p, rect, cap, val, sub, col):
        p.setPen(QColor(style.TEXT_MUTED))
        p.setFont(style.font(size=7.5, weight=800))
        p.drawText(QRectF(rect.x(), rect.y(), rect.width(), 14), Qt.AlignHCenter, cap)
        p.setPen(col)
        p.setFont(style.font(style.MONO_FAMILY, 15, bold=True))
        p.drawText(QRectF(rect.x(), rect.y() + 14, rect.width(), 26), Qt.AlignHCenter, val)
        p.setPen(QColor(style.TEXT_FAINT))
        p.setFont(style.font(size=7.5))
        p.drawText(QRectF(rect.x(), rect.y() + 40, rect.width(), 14), Qt.AlignHCenter, sub)
