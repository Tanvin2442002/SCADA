"""Level-4 Diagnostics (SPEC §5.4): per-poller link status, last-read times,
error counters, heartbeat status, the full every-signal operator/truth table
(engineering detail kept off the operator screen), and the IEC-62443 write
audit tail."""
from __future__ import annotations
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QTableWidget, QTableWidgetItem,
    QAbstractItemView, QHeaderView, QTabWidget,
)

import tags as tagmod
from ui import style

POLL_HEADERS = ["Target", "PLC", "Feed", "Endpoint", "Link", "Errors",
                "Last read", "HB ctr", "HB write"]
AUDIT_HEADERS = ["Time", "Signal", "Value", "Role", "Source", "Allowed", "OK"]


def _ago(ts):
    if not ts:
        return "never"
    d = time.time() - ts
    return "now" if d < 1.5 else f"{d:.0f}s ago"


class DiagnosticsView(QWidget):
    def __init__(self, audit=None, signals: QWidget | None = None, parent=None):
        super().__init__(parent)
        self._audit = audit
        self._rows: dict[str, int] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 16)
        root.setSpacing(10)

        tabs = QTabWidget()
        root.addWidget(tabs, 1)

        links = QWidget(); lv = QVBoxLayout(links)
        lv.setContentsMargins(0, 10, 0, 0); lv.setSpacing(8)
        lv.addWidget(self._hdr("POLLER LINKS"))
        self.poll = self._table(POLL_HEADERS)
        lv.addWidget(self.poll, 1)
        tabs.addTab(links, "Links")

        if signals is not None:
            sw = QWidget(); sv = QVBoxLayout(sw)
            sv.setContentsMargins(0, 10, 0, 0)
            sv.addWidget(signals, 1)
            tabs.addTab(sw, "All Signals")

        aud = QWidget(); av = QVBoxLayout(aud)
        av.setContentsMargins(0, 10, 0, 0); av.setSpacing(8)
        av.addWidget(self._hdr("COMMAND AUDIT LOG  (IEC 62443)"))
        self.audit_tbl = self._table(AUDIT_HEADERS)
        av.addWidget(self.audit_tbl, 1)
        tabs.addTab(aud, "Command Audit")

    def _hdr(self, text):
        l = QLabel(text); l.setObjectName("sectionHeader"); return l

    def _table(self, headers):
        t = QTableWidget(); t.setColumnCount(len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setShowGrid(False)
        t.setAlternatingRowColors(False)
        t.verticalHeader().setDefaultSectionSize(34)
        hh = t.horizontalHeader()
        for c in range(len(headers)):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        return t

    def update_status(self, s):
        name = s["target"]
        if name not in self._rows:
            self._rows[name] = self.poll.rowCount()
            self.poll.insertRow(self.poll.rowCount())
        r = self._rows[name]
        vals = [name, s["plc"], s["feed"], f"{s['host']}:{s['port']}",
                "ONLINE" if s["connected"] else "LOST", str(s["errors"]),
                _ago(s["last_ok_ts"]),
                "—" if s.get("hb_counter") is None else str(s["hb_counter"]),
                _ago(s["last_hb_write_ts"]) if s.get("primary") else "—"]
        for c, v in enumerate(vals):
            it = QTableWidgetItem(v)
            if c == 4:
                it.setForeground(QColor(style.GOOD if s["connected"] else "#ffffff"))
                if not s["connected"]:
                    it.setBackground(QColor(style.HIGH))
                it.setTextAlignment(Qt.AlignCenter)
            self.poll.setItem(r, c, it)

    def refresh_audit(self):
        if not self._audit:
            return
        entries = self._audit.recent(80)[::-1]
        self.audit_tbl.setRowCount(len(entries))
        for r, e in enumerate(entries):
            d = e.data
            raw = d.get("tag", "")
            vals = [time.strftime("%H:%M:%S", time.localtime(e.ts)),
                    tagmod.display(raw), str(d.get("value", "")), d.get("role", ""),
                    d.get("source", ""),
                    "yes" if d.get("allowed") else "DENIED",
                    "" if d.get("ok") is None else ("ok" if d.get("ok") else "FAIL")]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 1:
                    it.setToolTip(f"{raw}  ·  {tagmod.eng_ref(raw)}")
                if c == 5 and not d.get("allowed"):
                    it.setForeground(QColor("#ffffff")); it.setBackground(QColor(style.HIGH))
                self.audit_tbl.setItem(r, c, it)
