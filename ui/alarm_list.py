"""ISA-18.2 alarm list + event log (SPEC §5.3, §5.4). Pure view over an
AlarmEngine; operator actions call back into the engine and (for RES_HMI) the
write path. Colour only on priority/state, per ISA-101."""
from __future__ import annotations
import time
from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget,
    QTableWidgetItem, QAbstractItemView, QHeaderView, QTabWidget, QLabel,
)

from alarms.engine import AlarmEngine, AlarmState
from ui import style

STATE_LABEL = {
    AlarmState.ACTIVE_UNACK: ("ACTIVE • UNACK", "high"),
    AlarmState.ACTIVE_ACK: ("ACTIVE • ACK", "med"),
    AlarmState.RTN_UNACK: ("RETURNED • UNACK", "low"),
    AlarmState.SHELVED: ("SHELVED", "normal"),
    AlarmState.NORMAL: ("NORMAL", "normal"),
}
AL_HEADERS = ["Pri", "Time", "Alarm", "State", "Value"]
EV_HEADERS = ["Time", "Pri", "Alarm", "Transition", "State"]


def _ts(t): return time.strftime("%H:%M:%S", time.localtime(t))


class AlarmList(QWidget):
    def __init__(self, engine: AlarmEngine,
                 on_reset: Optional[Callable[[], None]] = None, parent=None):
        super().__init__(parent)
        self.engine = engine
        self._on_reset = on_reset
        self._selected_key: Optional[str] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 16)
        root.setSpacing(8)

        hdr = QLabel("ALARM & EVENT MANAGEMENT")
        hdr.setObjectName("sectionHeader")
        root.addWidget(hdr)

        tabs = QTabWidget()
        root.addWidget(tabs, 1)

        # --- active alarms tab ---
        active = QWidget(); av = QVBoxLayout(active); av.setContentsMargins(0, 10, 0, 0)
        self.table = self._make_table(AL_HEADERS)
        self.table.itemSelectionChanged.connect(self._sel_changed)
        av.addWidget(self.table, 1)

        bar = QHBoxLayout()
        self.b_ack = QPushButton("Acknowledge")
        self.b_ackall = QPushButton("Ack All")
        self.b_shelve = QPushButton("Shelve / Unshelve")
        self.b_reset = QPushButton("Reset Overcurrent Alarm")
        self.b_ack.clicked.connect(self._ack)
        self.b_ackall.clicked.connect(self._ack_all)
        self.b_shelve.clicked.connect(self._shelve)
        self.b_reset.clicked.connect(self._reset)
        for b in (self.b_ack, self.b_ackall, self.b_shelve):
            bar.addWidget(b)
        bar.addStretch()
        bar.addWidget(self.b_reset)
        av.addLayout(bar)
        tabs.addTab(active, "Active Alarms")

        # --- event log tab ---
        logw = QWidget(); lv = QVBoxLayout(logw); lv.setContentsMargins(0, 10, 0, 0)
        self.events = self._make_table(EV_HEADERS)
        lv.addWidget(self.events, 1)
        tabs.addTab(logw, "Event Log")

        self.refresh()

    def _make_table(self, headers):
        t = QTableWidget()
        t.setColumnCount(len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSelectionMode(QAbstractItemView.SingleSelection)
        t.setShowGrid(False)
        t.verticalHeader().setDefaultSectionSize(36)
        hh = t.horizontalHeader()
        for c in range(len(headers)):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        return t

    # -- actions --------------------------------------------------------------
    def _sel_changed(self):
        rows = self.table.selectionModel().selectedRows()
        self._selected_key = (self.table.item(rows[0].row(), 0).data(Qt.UserRole)
                              if rows else None)

    def _ack(self):
        if self._selected_key:
            self.engine.acknowledge(self._selected_key)
            self.refresh()

    def _ack_all(self):
        self.engine.acknowledge_all(); self.refresh()

    def _shelve(self):
        if self._selected_key:
            al = next((a for a in self.engine.all_alarms()
                       if a.key == self._selected_key), None)
            if al:
                self.engine.shelve(self._selected_key, not al.shelved)
                self.refresh()

    def _reset(self):
        if self._on_reset:
            self._on_reset()

    # -- rendering ------------------------------------------------------------
    def refresh(self):
        alarms = self.engine.active()
        self.table.setRowCount(len(alarms))
        for r, a in enumerate(alarms):
            pri = QTableWidgetItem(style.PRIORITY_NAME.get(a.priority, "?"))
            pri.setData(Qt.UserRole, a.key)
            pri.setTextAlignment(Qt.AlignCenter)
            pri.setBackground(QColor(style.PRIORITY_COLOR.get(a.priority, style.LOW)))
            pri.setForeground(QColor("#ffffff"))
            self.table.setItem(r, 0, pri)
            self.table.setItem(r, 1, QTableWidgetItem(_ts(a.ts_changed)))
            self.table.setItem(r, 2, QTableWidgetItem(a.label))
            label, level = STATE_LABEL.get(a.state, ("?", "normal"))
            st = QTableWidgetItem(label)
            if level != "normal":
                st.setForeground(QColor(style.PRIORITY_COLOR.get(a.priority, style.MED)))
            self.table.setItem(r, 3, st)
            val = "" if a.value is None else (
                "ON" if a.value is True else "OFF" if a.value is False else f"{a.value:g}")
            self.table.setItem(r, 4, QTableWidgetItem(val))
        self.b_ack.setEnabled(bool(alarms))
        self.b_shelve.setEnabled(bool(alarms))

        # event log (most recent first)
        evs = self.engine.event_log[-200:][::-1]
        self.events.setRowCount(len(evs))
        for r, e in enumerate(evs):
            self.events.setItem(r, 0, QTableWidgetItem(_ts(e.ts)))
            self.events.setItem(r, 1, QTableWidgetItem(style.PRIORITY_NAME.get(e.priority, "?")))
            self.events.setItem(r, 2, QTableWidgetItem(e.label))
            tr = QTableWidgetItem(e.transition)
            if e.transition == "ALARM":
                tr.setForeground(QColor(style.HIGH))
            elif e.transition in ("ACK", "RETURN"):
                tr.setForeground(QColor(style.GOOD))
            self.events.setItem(r, 3, tr)
            self.events.setItem(r, 4, QTableWidgetItem(e.state))
