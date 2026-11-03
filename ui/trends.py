"""Level-3 Detail: live trend of the PLC2 analog PV, operator vs truth, with
threshold setpoint lines (SPEC §5.4). pyqtgraph, styled to the ISA-101 palette.
Divergence between the two curves is the visual signature of scenario 2."""
from __future__ import annotations
import time
from collections import deque

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QHBoxLayout
import pyqtgraph as pg

from core.reading import Quality
from ui import style
from ui.widgets import StatTile

WINDOW_S = 120          # seconds of history shown
MAXLEN = 4000


class TrendView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._t0 = time.time()
        self._truth = deque(maxlen=MAXLEN)   # (t, v)
        self._oper = deque(maxlen=MAXLEN)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 16)
        root.setSpacing(10)
        hdr = QLabel("GENERATOR CURRENT TREND  ·  SCREEN VALUE VS PLC TRUTH")
        hdr.setObjectName("sectionHeader")
        root.addWidget(hdr)

        row = QHBoxLayout(); row.setSpacing(10)
        self.t_truth = StatTile("PLC truth")
        self.t_oper = StatTile("On screen")
        self.t_delta = StatTile("Divergence")
        for t in (self.t_truth, self.t_oper, self.t_delta):
            row.addWidget(t)
        root.addLayout(row)

        pg.setConfigOptions(antialias=True)
        self.plot = pg.PlotWidget()
        self.plot.setBackground(style.PANEL)
        self.plot.showGrid(x=True, y=True, alpha=0.12)
        self.plot.setYRange(0, 239)
        self.plot.setLabel("left", "current (raw 0–239)")
        self.plot.setLabel("bottom", "seconds")
        ax_pen = pg.mkPen(style.TEXT_MUTED)
        for ax in ("left", "bottom"):
            self.plot.getAxis(ax).setPen(ax_pen)
            self.plot.getAxis(ax).setTextPen(ax_pen)
        self.plot.addLegend(offset=(-10, 10))

        # threshold setpoint lines (160 high, 196 high-high)
        for y, col, name in ((160, style.MED, "H 160"), (196, style.HIGH, "HH 196")):
            line = pg.InfiniteLine(pos=y, angle=0,
                                   pen=pg.mkPen(col, width=1, style=Qt.DashLine))
            self.plot.addItem(line)
        self.c_truth = self.plot.plot([], [], name="PLC truth",
                                      pen=pg.mkPen(style.STEEL_HI, width=2))
        self.c_oper = self.plot.plot([], [], name="on screen",
                                     pen=pg.mkPen(style.MED, width=2, style=Qt.DashLine))
        root.addWidget(self.plot, 1)

    def update_readings(self, feed, readings):
        pv = readings.get("P2_PV")
        if pv is None or pv.value is None or pv.quality is Quality.BAD:
            return
        now = time.time() - self._t0
        buf = self._truth if feed == "truth" else self._oper
        buf.append((now, float(pv.value)))
        self._redraw(now)
        tile = self.t_truth if feed == "truth" else self.t_oper
        lvl = ("high" if pv.value >= 196 else "med" if pv.value >= 160 else "normal")
        tile.set_value(f"{pv.value:g}", "stale" if pv.quality is Quality.STALE else lvl,
                       sub="raw 0–239")
        self._update_delta()

    def _redraw(self, now):
        lo = now - WINDOW_S
        for buf, curve in ((self._truth, self.c_truth), (self._oper, self.c_oper)):
            xs = [t for t, _ in buf if t >= lo]
            ys = [v for t, v in buf if t >= lo]
            curve.setData(xs, ys)
        if now > WINDOW_S:
            self.plot.setXRange(lo, now)

    def _update_delta(self):
        if not self._truth or not self._oper:
            self.t_delta.set_value("—", "nodata"); return
        d = abs(self._oper[-1][1] - self._truth[-1][1])
        self.t_delta.set_value(f"{d:g}", "high" if d > 1.0 else "ok",
                               sub="screen − PLC  (should be 0)")
