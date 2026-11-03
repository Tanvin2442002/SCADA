"""Level-1 Overview (SPEC §5.4): whole system at a glance — link status for
both PLCs, alarm summary, and the data-integrity verdict. Calm grey unless
something is abnormal."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel,
)

from core.reading import Quality
from ui import style
from ui.widgets import Panel, StatTile, StatusPill
from core.drive import selector_level, relay_level, hold_reason
import config


class _PlcCard(Panel):
    def __init__(self, plc: str, role: str):
        super().__init__(f"{plc}  ·  {role}")
        host = config.PLC_HOSTS.get(plc, "?")
        top = QHBoxLayout()
        self.ip = QLabel(f"{host}:502")
        self.ip.setObjectName("label")
        self.link = StatusPill("NO DATA")
        self.title_row.addWidget(self.ip)
        self.title_row.addWidget(self.link)

        grid = QGridLayout(); grid.setSpacing(12)
        self.tiles: dict[str, StatTile] = {}
        self.body_lay.addLayout(grid)
        self._grid = grid

    def add_tiles(self, specs):
        for i, (key, cap) in enumerate(specs):
            t = StatTile(cap, size=28)
            self.tiles[key] = t
            self._grid.addWidget(t, i // 2, i % 2)


class OverviewView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._truth: dict = {}
        self._status: dict[str, dict] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 8, 14, 10)
        root.setSpacing(10)

        # KPI row
        kpis = QHBoxLayout(); kpis.setSpacing(10)
        self.k_alarms = StatTile("Active Alarms")
        self.k_top = StatTile("Highest Priority")
        self.k_integrity = StatTile("Data Integrity")
        self.k_hb1 = StatTile("PLC1 Watchdog")
        self.k_hb2 = StatTile("PLC2 Watchdog")
        for t, plc in ((self.k_hb1, "PLC1"), (self.k_hb2, "PLC2")):
            t.setToolTip(f"The HMI writes a changing value to {plc} %MW4 every "
                         f"{config.HEARTBEAT_INTERVAL_S}s. If {plc} sees no change "
                         f"for {config.SIGF_TIMEOUT_S}s it trips its stale-data "
                         f"fault and (PLC1) opens every supply relay.")
        for t in (self.k_alarms, self.k_top, self.k_integrity, self.k_hb1, self.k_hb2):
            kpis.addWidget(t)
        # Integrity/MITM surfacing is gated: hide the tile when the operator
        # isn't meant to see data-integrity alerts (it would otherwise sit blank).
        self.k_integrity.setVisible(config.SHOW_INTEGRITY_ALARMS)
        root.addLayout(kpis)

        # PLC cards
        cards = QHBoxLayout(); cards.setSpacing(10)
        self.card1 = _PlcCard("PLC1", "Turbine drive")
        self.card1.add_tiles([("selector", "Supply Selector"),
                              ("drive", "Turbine Power"),
                              ("P1_HSTP", "Hard-Stop"),
                              ("P1_SIGF", "Data Freshness")])
        self.card2 = _PlcCard("PLC2", "Overcurrent monitor")
        self.card2.add_tiles([("P2_PV", "Generator Current"),
                              ("P2_CURHF", "Overcurrent Alarm"),
                              ("P2_STPF", "Stop-Fault"),
                              ("P2_SIGF", "Data Freshness")])
        cards.addWidget(self.card1); cards.addWidget(self.card2)
        root.addLayout(cards)

        # recent alarm events — what changed, in plain words
        self.events = Panel("Recent Events")
        self._ev_rows = []
        for _ in range(5):
            row = QHBoxLayout(); row.setSpacing(14)
            t = QLabel(""); t.setFixedWidth(70)
            t.setStyleSheet(f"font-family:{style.MONO}; color:{style.TEXT_MUTED};")
            tr = QLabel(""); tr.setFixedWidth(80)
            msg = QLabel("")
            row.addWidget(t); row.addWidget(tr); row.addWidget(msg, 1)
            self.events.body_lay.addLayout(row)
            self._ev_rows.append((t, tr, msg))
        self.events.body_lay.addStretch(1)
        self._ev_rows[0][2].setText("No alarm events yet.")
        self._ev_rows[0][2].setStyleSheet(f"color:{style.TEXT_FAINT};")
        root.addWidget(self.events, 1)

    # -- inputs ---------------------------------------------------------------
    def update_readings(self, feed, readings):
        if feed != "truth":
            return
        self._truth.update(readings)
        self._refresh_cards()

    def update_status(self, status):
        self._status[status["target"]] = status
        self._refresh_links()

    def update_alarms(self, engine):
        self._refresh_events(engine)
        active = engine.active()
        unack = sum(1 for a in active if "UNACK" in a.state.name)
        self.k_alarms.set_value(str(len(active)), "high" if active else "ok",
                                sub=f"{unack} unacknowledged" if active else "all clear")
        if active:
            top = active[0].priority
            self.k_top.set_value(style.PRIORITY_NAME.get(top, "?"),
                                 {1: "high", 2: "med", 3: "low"}.get(top, "normal"))
        else:
            self.k_top.set_value("None", "ok", sub="all normal")

    def _refresh_events(self, engine):
        import time as _t
        evs = engine.event_log[-len(self._ev_rows):][::-1]
        if not evs:
            return
        for (t, tr, msg), e in zip(self._ev_rows, evs + [None] * len(self._ev_rows)):
            if e is None:
                t.setText(""); tr.setText(""); msg.setText(""); continue
            t.setText(_t.strftime("%H:%M:%S", _t.localtime(e.ts)))
            col = {"ALARM": style.PRIORITY_COLOR.get(e.priority, style.MED),
                   "RETURN": style.TEXT_MUTED, "ACK": style.TEXT_MUTED}.get(
                       e.transition, style.TEXT_MUTED)
            tr.setText(e.transition)
            tr.setStyleSheet(f"color:{col}; font-weight:800; font-size:11px;"
                             f"letter-spacing:1px;")
            msg.setText(e.label)
            msg.setStyleSheet(f"color:{style.TEXT if e.transition == 'ALARM' else style.TEXT_MUTED};")

    def set_integrity(self, mismatches: int):
        if mismatches > 0:
            self.k_integrity.set_value("MISMATCH", "high",
                                       sub=f"{mismatches} signal(s) — possible MITM")
        else:
            self.k_integrity.set_value("OK", "ok", sub="screen matches PLC")

    # -- rendering ------------------------------------------------------------
    def _bool_tile(self, tile, reading, on="ACTIVE", off="Clear",
                   true_level="high"):
        if reading is None or reading.value is None or reading.quality is Quality.BAD:
            tile.set_value("—", "nodata", sub=""); return
        if reading.value:
            tile.set_value(on, true_level, sub="")
        else:
            tile.set_value(off, "normal", sub="")

    def _refresh_cards(self):
        r = self._truth
        # PLC1
        lvl = selector_level(r)
        if lvl is not None:
            stale = r["P1_STATUS"].quality is Quality.STALE
            self.card1.tiles["selector"].set_value(
                config.SELECTOR_LABELS[lvl], "stale" if stale else "normal",
                sub="selector knob")
            relay = relay_level(r)
            hstp = r.get("P1_HSTP")
            if hstp is not None and hstp.value:
                self.card1.tiles["drive"].set_value("STOPPED", "high", sub="hard-stop")
            elif relay:
                self.card1.tiles["drive"].set_value(
                    "POWERED", "normal",
                    sub=f"relay {config.RELAY_NAMES[relay]} · {config.SELECTOR_LABELS[relay]} supply")
            elif lvl and relay == 0:
                self.card1.tiles["drive"].set_value("HELD OFF", "med",
                                                    sub=f"relays open — {hold_reason(r)}")
            else:
                self.card1.tiles["drive"].set_value("Idle", "normal", sub="no supply")
        else:
            self.card1.tiles["selector"].set_value("—", "nodata", sub="")
            self.card1.tiles["drive"].set_value("—", "nodata", sub="")
        self._bool_tile(self.card1.tiles["P1_HSTP"], r.get("P1_HSTP"),
                        on="ENGAGED", off="Released")
        self._bool_tile(self.card1.tiles["P1_SIGF"], r.get("P1_SIGF"),
                        on="STALE", off="Fresh", true_level="stale")
        # PLC2
        pv = r.get("P2_PV")
        if pv and pv.value is not None and pv.quality is not Quality.BAD:
            lv = ("high" if pv.value >= 196 else "med" if pv.value >= 160 else "normal")
            if pv.quality is Quality.STALE: lv = "stale"
            self.card2.tiles["P2_PV"].set_value(f"{pv.value:g}", lv, sub="raw 0–239")
        else:
            self.card2.tiles["P2_PV"].set_value("—", "nodata")
        self._bool_tile(self.card2.tiles["P2_CURHF"], r.get("P2_CURHF"))
        self._bool_tile(self.card2.tiles["P2_STPF"], r.get("P2_STPF"))
        self._bool_tile(self.card2.tiles["P2_SIGF"], r.get("P2_SIGF"),
                        on="STALE", off="Fresh", true_level="stale")

    def _refresh_links(self):
        import time as _t
        for plc, card, hb in (("PLC1", self.card1, self.k_hb1),
                              ("PLC2", self.card2, self.k_hb2)):
            truth = self._status.get(f"{plc}-truth")
            if not truth:
                card.link.set_state("NO DATA", "normal"); continue
            card.link.set_state("ONLINE" if truth["connected"] else "LINK LOST",
                                "ok" if truth["connected"] else "high")
            sigf = self._truth.get("P1_SIGF" if plc == "PLC1" else "P2_SIGF")
            last = truth.get("last_hb_write_ts")
            if sigf is not None and sigf.value:
                hb.set_value("TRIPPED", "high", sub="stale-data fault in PLC")
            elif not last:
                hb.set_value("NOT FED", "high", sub="no heartbeat written yet")
            else:
                age = _t.time() - last
                if age >= config.SIGF_TIMEOUT_S:
                    hb.set_value("NOT FED", "high", sub=f"last write {age:.0f}s ago")
                elif age >= config.HEARTBEAT_INTERVAL_S * 2:
                    hb.set_value("LATE", "med", sub=f"last write {age:.0f}s ago")
                else:
                    hb.set_value("FED", "ok", sub=f"last write {age:.0f}s ago")
