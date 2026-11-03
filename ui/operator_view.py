"""Dual operator/truth display (SPEC §5.2).

Two views share the comparison logic here:
  * KeySignals   -- the OPERATOR screen: only the handful of signals an operator
                    acts on, in plain words, with a single verified/mismatch
                    check per row. Truth is shown only when it disagrees.
  * OperatorView -- the full every-tag table (engineering detail), shown on the
                    Diagnostics screen.

Shows, for every tag, the OPERATOR feed value beside the TRUTH feed value and a
mismatch indicator. In normal operation the two columns agree and the screen
stays neutral grey. When they diverge beyond config.MISMATCH_TOLERANCE (the
signature of a Modbus man-in-the-middle, scenario 2) the row and a top banner
turn to the caution colour.

This widget holds NO Modbus logic and starts no threads. It renders whatever
Readings it is handed via `apply_readings()`. Until a poller is wired in (next
phase) every value shows the no-data placeholder -- this is a static screen,
not a simulator.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView,
)

from core.reading import Reading, Quality
import config
import tags as tagmod
from ui import style

COL_SIG, COL_OP, COL_TRUTH, COL_STATUS = range(4)
HEADERS = ["Signal", "Operator feed", "Truth feed", "Status"]


def _fmt(reading: Reading | None, unit: str) -> tuple[str, str]:
    """Return (display text, state) for one feed's reading.
    state in {"nodata","good","stale","bad"}."""
    if reading is None or reading.value is None:
        return style.NODATA, "nodata"
    if reading.quality is Quality.BAD:
        return "BAD", "bad"
    if isinstance(reading.value, bool):
        text = "ON" if reading.value else "OFF"
    else:
        text = f"{reading.value:g}"
        if unit:
            text += f" {unit}"
    if reading.quality is Quality.STALE:
        return text + " (stale)", "stale"
    return text, "good"


def _mismatch(op: Reading | None, truth: Reading | None) -> bool:
    """True when operator and truth disagree beyond tolerance.
    Only meaningful when both feeds have a usable value."""
    if op is None or truth is None:
        return False
    if op.value is None or truth.value is None:
        return False
    if op.quality is Quality.BAD or truth.quality is Quality.BAD:
        return False
    if isinstance(op.value, bool) or isinstance(truth.value, bool):
        return bool(op.value) != bool(truth.value)
    return abs(float(op.value) - float(truth.value)) > config.MISMATCH_TOLERANCE


class OperatorView(QWidget):
    """Dual-feed comparison screen."""

    mismatch_count_changed = Signal(int)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._operator: dict[str, Reading] = {}
        self._truth: dict[str, Reading] = {}
        self._row_of: dict[str, int] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        title = QLabel("ALL SIGNALS — OPERATOR FEED VS TRUTH FEED  (ENGINEERING)")
        title.setObjectName("sectionHeader")
        layout.addWidget(title)

        # Data-integrity banner: hidden unless a mismatch exists (colour only
        # for abnormal states, ISA-101).
        self.banner = QLabel()
        self.banner.setObjectName("banner")
        self.banner.setAlignment(Qt.AlignCenter)
        self.banner.hidden_style = (f"background:{style.PANEL}; color:{style.TEXT_MUTED};"
                                    f"border-radius:8px; padding:8px;")
        self._set_banner(0)
        layout.addWidget(self.banner)

        self.table = QTableWidget(self)
        self.table.setColumnCount(len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setDefaultSectionSize(30)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(COL_SIG, QHeaderView.Stretch)
        for c in (COL_OP, COL_TRUTH, COL_STATUS):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        layout.addWidget(self.table)

        self._build_rows()

    # -- construction ---------------------------------------------------------
    def _build_rows(self):
        """One section header per PLC, then its tags. Built once; values fill
        in as readings arrive."""
        plcs = ["PLC1", "PLC2"]
        total = sum(len(tagmod.tags_for(p)) for p in plcs) + len(plcs)
        self.table.setRowCount(total)
        r = 0
        for plc in plcs:
            host = config.PLC_HOSTS.get(plc, "?")
            self._make_section_row(r, f"{plc}  ({host})")
            r += 1
            for tag in tagmod.tags_for(plc):
                self._make_tag_row(r, tag)
                self._row_of[tag.name] = r
                r += 1

    def _make_section_row(self, row: int, label: str):
        item = QTableWidgetItem(label)
        item.setBackground(QColor(style.HEADER))
        f = item.font(); f.setBold(True); item.setFont(f)
        self.table.setItem(row, 0, item)
        self.table.setSpan(row, 0, 1, len(HEADERS))

    def _make_tag_row(self, row: int, tag: tagmod.Tag):
        sig = QTableWidgetItem(tag.label or tag.name)
        # engineering detail stays available on hover / in Diagnostics
        sig.setToolTip(f"{tagmod.eng_ref(tag.name)}\n{tag.desc}")
        if tag.writable:
            f = sig.font(); f.setItalic(True); sig.setFont(f)
        self.table.setItem(row, COL_SIG, sig)
        for c in (COL_OP, COL_TRUTH):
            it = QTableWidgetItem(style.NODATA)
            it.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, c, it)
        st = QTableWidgetItem("no data")
        st.setTextAlignment(Qt.AlignCenter)
        st.setForeground(QColor(style.TEXT_MUTED))
        self.table.setItem(row, COL_STATUS, st)

    # -- live updates ---------------------------------------------------------
    @Slot(str, dict)
    def apply_readings(self, feed: str, readings: dict[str, Reading]):
        """Receive one feed's latest readings. `feed` is 'operator' or 'truth'
        (from the poller target). Tag names are globally unique (P1_/P2_), so
        both PLCs' feeds merge safely by category."""
        store = self._operator if feed == "operator" else self._truth
        store.update(readings)
        for name in readings:
            if name in self._row_of:
                self._refresh_row(name)
        self._recount()

    def _refresh_row(self, name: str):
        row = self._row_of[name]
        tag = tagmod.get(name)
        op, truth = self._operator.get(name), self._truth.get(name)

        op_text, op_state = _fmt(op, tag.unit)
        tr_text, tr_state = _fmt(truth, tag.unit)
        self._set_value_cell(row, COL_OP, op_text, op_state)
        self._set_value_cell(row, COL_TRUTH, tr_text, tr_state)

        bad = _mismatch(op, truth)
        status = self.table.item(row, COL_STATUS)
        if bad:
            status.setText("MISMATCH")
            status.setForeground(QColor("#1a1205"))
            status.setBackground(QColor(style.MED))
        elif op_state == "nodata" and tr_state == "nodata":
            status.setText("no data")
            status.setForeground(QColor(style.TEXT_MUTED))
            status.setBackground(QColor(style.PANEL))
        elif op_state in ("bad",) or tr_state in ("bad",):
            status.setText("comm bad")
            status.setForeground(QColor("#ffffff"))
            status.setBackground(QColor(style.HIGH))
        elif op_state == "stale" or tr_state == "stale":
            status.setText("stale")
            status.setForeground(QColor("#ffffff"))
            status.setBackground(QColor(style.STALE))
        else:
            status.setText("matched")
            status.setForeground(QColor(style.GOOD))
            status.setBackground(QColor(style.PANEL))

    def _set_value_cell(self, row: int, col: int, text: str, state: str):
        it = self.table.item(row, col)
        it.setText(text)
        colour = {
            "nodata": style.TEXT_MUTED,
            "good": style.TEXT,
            "stale": style.STALE,
            "bad": style.HIGH,
        }[state]
        it.setForeground(QColor(colour))

    def _recount(self):
        n = sum(
            1 for name in self._row_of
            if _mismatch(self._operator.get(name), self._truth.get(name))
        )
        self._set_banner(n)
        self.mismatch_count_changed.emit(n)

    def _set_banner(self, n: int):
        if n > 0 and config.SHOW_INTEGRITY_ALARMS:
            self.banner.setText(
                f"⚠  DATA INTEGRITY ALERT — {n} operator/truth mismatch(es): "
                f"possible Modbus man-in-the-middle"
            )
            self.banner.setStyleSheet(
                f"background:{style.MED}; color:#1a1205; border-radius:8px;"
                f"padding:8px; font-weight:800;")
        else:
            self.banner.setText("Data integrity OK — operator and truth feeds agree")
            self.banner.setStyleSheet(self.banner.hidden_style)


# ---------------------------------------------------------------------------
# Operator-facing compact list
# ---------------------------------------------------------------------------
def _usable(r: Reading | None) -> bool:
    return r is not None and r.value is not None and r.quality is not Quality.BAD


def _sel_level(r: Reading | None):
    if not _usable(r):
        return None
    v = int(r.value)
    return 3 if v & 4 else 2 if v & 2 else 1 if v & 1 else 0


class _Row:
    """One operator signal: label, source tags, and how to show it."""

    def __init__(self, label, names, kind, on_text="ACTIVE", off_text="Clear",
                 on_level="high"):
        self.label, self.names, self.kind = label, names, kind
        self.on_text, self.off_text, self.on_level = on_text, off_text, on_level

    def view(self, feed: dict) -> tuple[object, str, str]:
        """-> (comparable value, text, level) for one feed."""
        rs = [feed.get(n) for n in self.names]
        if not any(_usable(r) for r in rs):
            return None, style.NODATA, "nodata"
        stale = any(r is not None and r.quality is Quality.STALE for r in rs)
        if self.kind == "current":
            v = float(rs[0].value)
            lvl = ("high" if v >= config.CURRENT_ALARM else
                   "med" if v >= config.CURRENT_WARN else "normal")
            return v, f"{v:g}", "stale" if stale else lvl
        if self.kind == "volts":
            v = float(rs[0].value)
            return v, f"{v:.1f} V", "stale" if stale else "normal"
        if self.kind == "selector":
            lvl = _sel_level(rs[0])
            return lvl, config.SELECTOR_LABELS.get(lvl, "?"), "stale" if stale else "normal"
        if self.kind == "relay":
            lvl = _sel_level(rs[0])
            text = (f"{config.RELAY_NAMES[lvl]} · {config.SELECTOR_LABELS[lvl]}"
                    if lvl else "All open")
            return lvl, text, "stale" if stale else "normal"
        on = any(_usable(r) and bool(r.value) for r in rs)
        return on, (self.on_text if on else self.off_text), \
            (self.on_level if on else ("stale" if stale else "normal"))

    def mismatch(self, op: dict, truth: dict) -> bool:
        return any(_mismatch(op.get(n), truth.get(n)) for n in self.names)


def _key_rows() -> list[_Row]:
    rows = [
        _Row("Generator Current", ["P2_PV"], "current"),
        _Row("Selector Knob", ["P1_STATUS"], "selector"),
        _Row("Supply Relay Closed", ["P1_NEED"], "relay"),
        _Row("Turbine Hard-Stop", ["P1_HSTP"], "bool", "ENGAGED", "Released"),
        _Row("Overcurrent Alarm", ["P2_CURHF"], "bool"),
        _Row("Generator Stop-Fault", ["P2_STPF"], "bool"),
        _Row("Alarm System", ["P1_AL_OFF", "P2_AL_OFF"], "bool",
             "DISABLED", "Enabled", "security"),
    ]
    if "P2_VOLTAGE" in tagmod.TAGS_BY_NAME:
        rows.insert(1, _Row("Generator Voltage", ["P2_VOLTAGE"], "volts"))
    return rows


class KeySignals(QWidget):
    """Plain-language operator list. One row per thing an operator acts on;
    each row is checked against the independent truth feed."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout
        from ui.widgets import Dot, StatusPill
        self._op: dict[str, Reading] = {}
        self._truth: dict[str, Reading] = {}
        self._all = [t.name for t in tagmod.TAGS]
        self.rows = _key_rows()

        card = QFrame(); card.setObjectName("panel")
        outer = QVBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 12); lay.setSpacing(6)

        top = QHBoxLayout()
        t = QLabel("KEY SIGNALS"); t.setObjectName("cardTitle")
        self.verdict = StatusPill("CHECKING")
        self.verdict.setToolTip("Every value is cross-checked against an independent "
                                "direct read of the PLC (truth feed).")
        top.addWidget(t); top.addStretch(1); top.addWidget(self.verdict)
        self.verdict.setVisible(config.SHOW_INTEGRITY_ALARMS)
        lay.addLayout(top)

        grid = QGridLayout(); grid.setHorizontalSpacing(12); grid.setVerticalSpacing(0)
        grid.setColumnStretch(1, 1)
        self._cells = []
        for i, row in enumerate(self.rows):
            dot = Dot()
            name = QLabel(row.label)
            name.setStyleSheet("font-size:14px; font-weight:600;")
            name.setToolTip("\n".join(f"{tagmod.eng_ref(n)}  —  {tagmod.display(n)}"
                                      for n in row.names))
            val = QLabel(style.NODATA)
            val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            chk = QLabel("")
            chk.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            chk.setMinimumWidth(130)
            r = i * 2
            grid.addWidget(dot, r, 0, Qt.AlignVCenter)
            grid.addWidget(name, r, 1)
            grid.addWidget(val, r, 2)
            grid.addWidget(chk, r, 3)
            for w in (name, val, chk):
                w.setMinimumHeight(40)
            if i < len(self.rows) - 1:
                sep = QFrame(); sep.setFixedHeight(1)
                sep.setStyleSheet(f"background:{style.GRID_SOFT};")
                grid.addWidget(sep, r + 1, 0, 1, 4)
            self._cells.append((dot, val, chk))
        lay.addLayout(grid)
        lay.addStretch(1)
        self.foot = QLabel("Full signal list and raw values: Diagnostics screen.")
        self.foot.setObjectName("label")
        lay.addWidget(self.foot)
        self._render()

    @Slot(str, dict)
    def apply_readings(self, feed: str, readings: dict[str, Reading]):
        (self._op if feed == "operator" else self._truth).update(readings)
        self._render()

    def _render(self):
        show_integrity = config.SHOW_INTEGRITY_ALARMS
        for row, (dot, val, chk) in zip(self.rows, self._cells):
            _v, text, level = row.view(self._op)
            bad = row.mismatch(self._op, self._truth) if show_integrity else False
            col = style.LEVEL_COLOR.get(level, style.TEXT)
            val.setText(text)
            val.setStyleSheet(f"font-family:{style.MONO}; font-size:17px;"
                              f"font-weight:700; color:{col};")
            dot.set_level("med" if bad else level)
            if not show_integrity:
                chk.setText("")
            elif bad:
                _tv, ttext, _tl = row.view(self._truth)
                chk.setText(f"⚠  PLC reads {ttext}")
                chk.setStyleSheet(f"color:{style.MED}; font-weight:800;")
            elif level == "nodata":
                chk.setText("")
            else:
                chk.setText("✓ verified")
                chk.setStyleSheet(f"color:{style.TEXT_FAINT}; font-size:11px;")

        if not show_integrity:
            # Integrity surfacing suppressed: keep the operator list neutral.
            self.foot.setText("Full signal list and raw values: Diagnostics screen.")
            self.foot.setStyleSheet(f"color:{style.TEXT_MUTED}; font-size:11px;")
            return

        total = sum(1 for n in self._all if _mismatch(self._op.get(n), self._truth.get(n)))
        if total:
            self.verdict.set_state(f"⚠ {total} MISMATCH", "med", blink=True)
            self.foot.setText("Screen values disagree with the PLC — possible "
                              "man-in-the-middle. Details: Diagnostics.")
            self.foot.setStyleSheet(f"color:{style.MED}; font-weight:700;")
        elif not self._truth:
            self.verdict.set_state("NO DATA", "normal")
        else:
            self.verdict.set_state("✓ FEEDS AGREE", "ok")
            self.foot.setText("Full signal list and raw values: Diagnostics screen.")
            self.foot.setStyleSheet(f"color:{style.TEXT_MUTED}; font-size:11px;")
