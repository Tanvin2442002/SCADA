"""Main window — ISA-101 layered HMI (SPEC §5.4). Ties the pollers, alarm
engine, logs and screens together.

Signal flow:
  PollerManager.readings_ready --> _on_readings --> screens + (truth) alarms
  PollerManager.status_changed --> overview link + diagnostics
  OperatorView.mismatch_count_changed --> alarm bar + overview integrity
A single refresh timer repaints the alarm-driven views (not per reading).

Design intent: alarms are evaluated on the TRUTH feed only, so a spoofed
operator feed can never mask a real alarm; the operator/truth divergence is
itself raised as an integrity alarm (scenario 2).
"""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, Slot, QTimer
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QStackedWidget, QButtonGroup, QScrollArea, QFrame,
)

import config
import tags as tagmod
from core.reading import Reading, Quality
from core.logs import AuditLog, EventLog
from alarms.engine import AlarmEngine
from plc.poller import PollerManager

from ui import style
from ui.widgets import StatusPill
from ui.operator_view import OperatorView, KeySignals, _mismatch
from ui.turbine_view import TurbineView
from ui.alarm_list import AlarmList
from ui.overview import OverviewView
from ui.trends import TrendView
from ui.diagnostics import DiagnosticsView
from ui.gauges import AnalogGauge
from ui.controls import ControlPanel
from core.drive import selector_level, relay_level, supply_volts

LEVELS = ["Overview", "Process", "Detail", "Diagnostics", "Alarms"]


class AlarmBar(QWidget):
    """Always-on strip: highest-priority active alarm + counts + integrity.
    Calm when normal; the whole strip takes the priority colour when not."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("alarmbar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(46)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 6, 16, 6)
        lay.setSpacing(12)
        self.state = StatusPill("STARTING")
        self.text = QLabel("Connecting to PLCs…")
        self.counts = QLabel("")
        self.integrity = QLabel("")
        for l in (self.text, self.counts, self.integrity):
            l.setStyleSheet("background:transparent;")
        lay.addWidget(self.state)
        lay.addWidget(self.text, 1)
        lay.addWidget(self.integrity)
        lay.addWidget(self.counts)
        self._paint_bg(None)

    def _paint_bg(self, colour):
        if colour is None:
            self.setStyleSheet(f"QWidget#alarmbar {{ background:{style.BG};"
                               f" border-bottom:1px solid {style.GRID_SOFT}; }}")
        else:
            self.setStyleSheet(f"QWidget#alarmbar {{ background:{style.BG};"
                               f" border-bottom:2px solid {colour}; }}")

    def set_summary(self, active):
        if not active:
            self.state.set_state("NORMAL", "ok")
            self.text.setText("No active alarms")
            self.text.setStyleSheet(f"background:transparent; color:{style.TEXT_MUTED};"
                                    f"font-weight:600;")
            self.counts.setText("")
            self._paint_bg(None)
            return
        top = active[0]
        lvl = {1: "high", 2: "med", 3: "low"}.get(top.priority, "low")
        unack = any("UNACK" in a.state.name for a in active)
        col = style.PRIORITY_COLOR.get(top.priority, style.MED)
        self.state.set_state(style.PRIORITY_NAME.get(top.priority, "?"), lvl, blink=unack)
        self.text.setText(top.label)
        self.text.setStyleSheet(
            f"background:transparent; font-size:14px; font-weight:800; color:{col};")
        counts = {}
        for a in active:
            counts[a.priority] = counts.get(a.priority, 0) + 1
        parts = [f"{counts[p]} {style.PRIORITY_NAME[p]}" for p in sorted(counts)]
        self.counts.setText("   ·   ".join(parts))
        self.counts.setStyleSheet(f"background:transparent; color:{style.TEXT_MUTED};"
                                  f"font-weight:700;")
        self._paint_bg(col)

    @Slot(int)
    def set_mismatch_count(self, n):
        if n > 0:
            self.integrity.setText(f"⚠  INTEGRITY · {n}")
            self.integrity.setStyleSheet(
                f"color:#1a1205; background:{style.MED}; padding:4px 12px;"
                f"border-radius:12px; font-weight:800;")
        else:
            self.integrity.setText("")
            self.integrity.setStyleSheet("background:transparent;")


class MainWindow(QMainWindow):
    def __init__(self, start_pollers: bool = True):
        super().__init__()
        self.setWindowTitle("Wind Turbine SCADA HMI")
        self.resize(1360, 860)
        self.role = config.DEFAULT_ROLE

        # --- backend ---
        self.audit = AuditLog(config.AUDIT_LOG_PATH)
        self.event_log = EventLog(config.EVENT_LOG_PATH)
        self.engine = AlarmEngine(event_sink=self._log_event)
        self.manager = PollerManager(audit=self.audit)
        self._operator: dict[str, Reading] = {}
        self._truth: dict[str, Reading] = {}

        # --- chrome ---
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        top = QWidget(); top.setObjectName("topbar")
        top.setAttribute(Qt.WA_StyledBackground, True)
        nav = QHBoxLayout(top)
        nav.setContentsMargins(18, 0, 18, 0)
        nav.setSpacing(4)
        brand = QVBoxLayout(); brand.setSpacing(0); brand.setContentsMargins(0, 8, 24, 8)
        b1 = QLabel("WIND TURBINE"); b1.setObjectName("brand")
        b2 = QLabel("SCADA  ·  MIST OT RANGE"); b2.setObjectName("brandSub")
        brand.addWidget(b1); brand.addWidget(b2)
        nav.addLayout(brand)
        self.nav_group = QButtonGroup(self)
        for i, name in enumerate(LEVELS):
            b = QPushButton(name.upper()); b.setObjectName("nav"); b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, idx=i: self.stack.setCurrentIndex(idx))
            self.nav_group.addButton(b, i)
            nav.addWidget(b)
        nav.addStretch()
        self.link_pills = {}
        for plc in ("PLC1", "PLC2"):
            pill = StatusPill(f"{plc}  ·  —")
            pill.setMinimumWidth(110)
            self.link_pills[plc] = pill
            nav.addWidget(pill)
        nav.addSpacing(14)
        self.clock = QLabel("--:--:--"); self.clock.setObjectName("clock")
        nav.addWidget(self.clock)
        nav.addSpacing(14)
        self.role_pill = StatusPill(self.role.upper())
        self.role_pill.setCursor(Qt.PointingHandCursor)
        self.role_pill.setToolTip("Click to switch operator / engineer role")
        self.role_pill.mousePressEvent = lambda _e: self._toggle_role()
        nav.addWidget(self.role_pill)
        root.addWidget(top)

        self.alarm_bar = AlarmBar()
        root.addWidget(self.alarm_bar)

        # --- screens ---
        self.overview = OverviewView()
        self.operator_view = OperatorView()      # full table (Diagnostics)
        self.key_signals = KeySignals()          # operator list (Process)
        self.turbine_view = TurbineView()
        self.trends = TrendView()
        self.diagnostics = DiagnosticsView(audit=self.audit, signals=self.operator_view)
        self.alarms = AlarmList(self.engine, on_reset=self._reset_curhf)
        self.ammeter = AnalogGauge("Ammeter  ·  Generator Current", "raw (0–239)",
                                   config.CURRENT_RANGE[0], config.CURRENT_RANGE[1],
                                   warn=config.CURRENT_WARN, alarm=config.CURRENT_ALARM,
                                   major=40, minor=10)
        vmarks = [(v, f"{v} V") for lvl, v in sorted(config.SELECTOR_VOLTS.items()) if v]
        self.voltmeter = AnalogGauge("Voltmeter  ·  Supply Voltage", "volts",
                                     config.VOLTAGE_RANGE[0], config.VOLTAGE_RANGE[1],
                                     major=5, minor=1, markers=vmarks, decimals=1)
        self.controls = ControlPanel(self.manager.submit_write, lambda: self.role)
        self._has_voltage = "P2_VOLTAGE" in tagmod.TAGS_BY_NAME
        if not self._has_voltage:
            self.voltmeter.setToolTip(
                "No voltage sensor is mapped, so the needle shows the supply whose\n"
                "relay PLC1 is energising (K1 12 V / K2 15 V / K3 24 V) — the\n"
                "switched-in supply, not a measurement. To measure: copy PLC2\n"
                "%IW0.101 to a spare %MW and set config.VOLTAGE_REGISTER.")

        # Each page is wrapped in a scroll area so the HMI fits ANY screen:
        # on a small laptop the content scrolls instead of being clipped; on a
        # large monitor it simply fills the space (scrollbars stay hidden).
        self.stack = QStackedWidget()
        for page in (self.overview, self._build_process(), self.trends,
                     self.diagnostics, self.alarms):
            self.stack.addWidget(self._scroll(page))
        root.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        # --- wiring ---
        self.manager.readings_ready.connect(self._on_readings)
        self.manager.status_changed.connect(self._on_status)
        if config.SHOW_INTEGRITY_ALARMS:
            self.operator_view.mismatch_count_changed.connect(self.alarm_bar.set_mismatch_count)
            self.operator_view.mismatch_count_changed.connect(self.overview.set_integrity)

        self._refresh = QTimer(self)
        self._refresh.timeout.connect(self._tick_views)
        self._refresh.start(600)

        self.nav_group.button(0).setChecked(True)
        self.stack.setCurrentIndex(0)

        if start_pollers:
            self.manager.start_all()

    def _scroll(self, page: QWidget) -> QScrollArea:
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        sa.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        sa.setWidget(page)
        return sa

    # -- process screen -------------------------------------------------------
    def _build_process(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(14, 8, 14, 10)
        lay.setSpacing(12)

        # LEFT: the machine
        self.turbine_view.setFixedWidth(360)
        lay.addWidget(self.turbine_view)

        # RIGHT: meters on top; controls + key signals below
        right = QVBoxLayout(); right.setSpacing(10)
        meters = QHBoxLayout(); meters.setSpacing(12)
        meters.addWidget(self.ammeter); meters.addWidget(self.voltmeter)
        right.addLayout(meters, 5)
        bottom = QHBoxLayout(); bottom.setSpacing(12)
        self.controls.setFixedWidth(380)
        bottom.addWidget(self.controls)
        bottom.addWidget(self.key_signals, 1)
        right.addLayout(bottom, 6)
        lay.addLayout(right, 1)
        return w

    # -- callbacks ------------------------------------------------------------
    @Slot(str, str, dict)
    def _on_readings(self, target: str, feed: str, readings: dict):
        store = self._operator if feed == "operator" else self._truth
        store.update(readings)
        self.operator_view.apply_readings(feed, readings)
        self.key_signals.apply_readings(feed, readings)
        self.overview.update_readings(feed, readings)
        self.trends.update_readings(feed, readings)
        if feed == "truth":
            self.turbine_view.update_state(self._truth)
            self._update_gauges()
            self.controls.reflect_state(self._truth)
            self.engine.evaluate(self._eval_readings())

    def _update_gauges(self):
        pv = self._truth.get("P2_PV")
        self.ammeter.set_value(pv.value if (pv and pv.quality is not Quality.BAD) else None)
        # Relay actually closed by PLC1 -> which supply is on the turbine.
        knob = selector_level(self._truth)
        relay = relay_level(self._truth)
        supplied = supply_volts(relay)
        self.voltmeter.set_target(supplied or None)
        if relay is None:
            path = ""
        elif relay:
            path = f"{config.RELAY_NAMES[relay]} closed · {config.SELECTOR_LABELS[relay]} supply"
        elif knob:
            path = f"knob {config.SELECTOR_LABELS[knob]} · relays held open"
        else:
            path = "all relays open"
        if self._has_voltage:
            v = self._truth.get("P2_VOLTAGE")
            val = v.value if (v and v.quality is not Quality.BAD) else None
            level = None
            if val is not None and supplied is not None:
                off = abs(float(val) - supplied) > config.VOLTAGE_TOLERANCE
                level = "med" if off else "normal"
            if v is not None and v.quality is Quality.STALE:
                level = "stale"
            self.voltmeter.set_value(val, level)
            self.voltmeter.set_sub(path)
        else:
            # No sensor: show the supply PLC1 has switched in, labelled as such.
            self.voltmeter.set_note("FROM RELAY STATE")
            self.voltmeter.set_value(supplied)
            self.voltmeter.set_sub(path)

    def _eval_readings(self) -> dict:
        """Truth readings + (optionally) synthetic per-PLC integrity booleans.
        When SHOW_INTEGRITY_ALARMS is off the integrity tags are not added, so
        the alarm engine never raises an operator-facing MITM alarm."""
        d = dict(self._truth)
        if config.SHOW_INTEGRITY_ALARMS:
            for plc, syn in (("PLC1", "P1_INTEGRITY"), ("PLC2", "P2_INTEGRITY")):
                names = [t.name for t in tagmod.tags_for(plc)]
                mism = any(_mismatch(self._operator.get(n), self._truth.get(n)) for n in names)
                d[syn] = Reading(syn, mism, Quality.GOOD)
        return d

    @Slot(dict)
    def _on_status(self, status: dict):
        if status.get("feed") == "truth":
            pill = self.link_pills.get(status.get("plc"))
            if pill is not None:
                ok = status.get("connected")
                pill.set_state(f"{status['plc']}  ·  {'ONLINE' if ok else 'LOST'}",
                               "ok" if ok else "high")
        self.overview.update_status(status)
        self.diagnostics.update_status(status)

    def _tick_views(self):
        self.clock.setText(time.strftime("%H:%M:%S"))
        self.alarms.refresh()
        self.alarm_bar.set_summary(self.engine.active())
        self.overview.update_alarms(self.engine)
        self.diagnostics.refresh_audit()

    def _reset_curhf(self):
        self.manager.submit_write("P2_RES_HMI", True, role=self.role, source="operator")

    def _toggle_role(self):
        self.role = "engineer" if self.role == "operator" else "operator"
        self.role_pill.set_state(self.role.upper(), "normal")

    def _log_event(self, ev):
        self.event_log.append(tag=ev.key, label=ev.label, priority=ev.priority,
                             transition=ev.transition, state=ev.state,
                             value=ev.value)

    def closeEvent(self, e):
        self.manager.stop_all()
        super().closeEvent(e)
