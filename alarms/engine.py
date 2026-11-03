"""ISA-18.2 / EEMUA-191 alarm engine (SPEC §5.3). Pure Python, no Qt, so it is
unit-testable in isolation.

State machine per alarm point:

    NORMAL --active--> ACTIVE_UNACK --ack--> ACTIVE_ACK
       ^                   |                     |
       |                 clear                 clear
       |                   v                     |
       +----ack----- RTN_UNACK <-----------------+ (if cleared while unacked)
                         |  \
                        ack  active --> ACTIVE_UNACK (re-alarm)
                         v
                       NORMAL

SHELVED temporarily suppresses annunciation but never silently drops the alarm;
the underlying condition keeps being evaluated and every transition is logged.

Alarm sources:
  * analog limit crossings from each Tag's ll/l/h/hh, with `deadband` to stop
    chatter (SPEC §5.1 fields);
  * digital points from tags.DIGITAL_ALARMS (coils + derived status bits);
  * data quality -- BAD (comms) and STALE (frozen PLC / SIGF) are alarms too,
    which is how scenario-1 anomalies get surfaced (SPEC §5.2).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Optional

from core.reading import Reading, Quality
import tags as tagmod


class AlarmState(Enum):
    NORMAL = "normal"
    ACTIVE_UNACK = "active-unack"
    ACTIVE_ACK = "active-ack"
    RTN_UNACK = "returned-unack"
    SHELVED = "shelved"


# Which states count as "demanding attention" for annunciation/counts.
ATTENTION = {AlarmState.ACTIVE_UNACK, AlarmState.ACTIVE_ACK, AlarmState.RTN_UNACK}


@dataclass
class AlarmEvent:
    ts: float
    key: str
    label: str
    priority: int
    transition: str          # e.g. "ALARM", "ACK", "RETURN", "SHELVE"
    state: str
    value: object = None


@dataclass
class AlarmDef:
    key: str
    label: str
    priority: int
    plc: str
    # test(readings) -> True (active) / False (clear) / None (no usable data)
    test: Callable[[dict[str, Reading]], Optional[bool]]


@dataclass
class Alarm:
    defn: AlarmDef
    state: AlarmState = AlarmState.NORMAL
    shelved: bool = False
    underlying: bool = False       # last evaluated raw condition
    ts_changed: float = field(default_factory=time.time)
    value: object = None

    @property
    def key(self): return self.defn.key
    @property
    def label(self): return self.defn.label
    @property
    def priority(self): return self.defn.priority


class AlarmEngine:
    """Owns all alarm points. `evaluate()` is called with each fresh readings
    batch; it returns the AlarmEvents generated this cycle (also appended to
    `event_log`, and handed to an optional sink for persistence)."""

    def __init__(self, event_sink: Optional[Callable[[AlarmEvent], None]] = None):
        self._alarms: dict[str, Alarm] = {}
        self.event_log: list[AlarmEvent] = []
        self._sink = event_sink
        self._build_points()

    # -- point construction ---------------------------------------------------
    def _build_points(self):
        for tag in tagmod.TAGS:
            self._add_analog_points(tag)
        for name, (active_val, pri, label) in tagmod.DIGITAL_ALARMS.items():
            plc = "PLC1" if name.startswith("P1") else "PLC2"
            self._add(AlarmDef(name, label, pri, plc,
                               self._digital_test(name, active_val)))
        # Quality alarms: comms loss on each PLC's heartbeat counter tag.
        for plc, hb in (("PLC1", "P1_HB_COUNTER"), ("PLC2", "P2_HB_COUNTER")):
            self._add(AlarmDef(f"{plc}_COMM", f"{plc} communication lost",
                               tagmod.PRI_HIGH, plc, self._quality_test(hb, Quality.BAD)))
            self._add(AlarmDef(f"{plc}_STALE", f"{plc} data stale / PLC frozen",
                               tagmod.PRI_HIGH, plc, self._quality_test(hb, Quality.STALE)))

    def _add_analog_points(self, tag: tagmod.Tag):
        words = {"HH": "Very High", "H": "High", "L": "Low", "LL": "Very Low"}
        specs = [("HH", tag.hh, "high"), ("H", tag.h, "high"),
                 ("L", tag.l, "low"), ("LL", tag.ll, "low")]
        for suffix, limit, direction in specs:
            if limit is None:
                continue
            key = f"{tag.name}:{suffix}"
            arrow = '>' if direction == 'high' else '<'
            unit = (' ' + tag.unit) if tag.unit else ''
            label = f"{tagmod.display(tag.name)} {words[suffix]} ({arrow} {limit:g}{unit})"
            pri = tagmod.PRI_HIGH if suffix in ("HH", "LL") else tag.priority
            self._add(AlarmDef(key, label, pri, tag.plc,
                               self._analog_test(key, tag.name, limit, direction, tag.deadband)))

    def _add(self, defn: AlarmDef):
        self._alarms[defn.key] = Alarm(defn)

    # -- test factories (with deadband latching for analog) -------------------
    def _analog_test(self, key, tag_name, limit, direction, deadband):
        def test(readings):
            r = readings.get(tag_name)
            if r is None or r.value is None or r.quality is Quality.BAD:
                return None
            v = float(r.value)
            al = self._alarms[key]
            if direction == "high":
                if al.underlying:
                    return v > (limit - deadband)   # stay active until below band
                return v >= limit
            else:
                if al.underlying:
                    return v < (limit + deadband)
                return v <= limit
        return test

    def _digital_test(self, name, active_val):
        def test(readings):
            r = readings.get(name)
            if r is None or r.value is None or r.quality is Quality.BAD:
                return None
            return bool(r.value) == bool(active_val)
        return test

    def _quality_test(self, tag_name, quality):
        def test(readings):
            r = readings.get(tag_name)
            if r is None:
                return None
            return r.quality is quality
        return test

    # -- evaluation -----------------------------------------------------------
    def evaluate(self, readings: dict[str, Reading]) -> list[AlarmEvent]:
        events: list[AlarmEvent] = []
        now = time.time()
        for al in self._alarms.values():
            cond = al.defn.test(readings)
            if cond is None:
                continue  # no usable data this cycle -> hold state
            r = readings.get(al.defn.key.split(":")[0])
            if r is not None:
                al.value = r.value
            if cond != al.underlying:
                al.underlying = cond
            self._step(al, cond, now, events)
        for ev in events:
            self.event_log.append(ev)
            if self._sink:
                self._sink(ev)
        return events

    def _step(self, al: Alarm, active: bool, now: float, events: list):
        if al.shelved:
            return  # suppressed; underlying already updated, no annunciation
        s = al.state
        new = s
        trans = None
        if s is AlarmState.NORMAL and active:
            new, trans = AlarmState.ACTIVE_UNACK, "ALARM"
        elif s is AlarmState.ACTIVE_UNACK and not active:
            new, trans = AlarmState.RTN_UNACK, "RETURN"
        elif s is AlarmState.ACTIVE_ACK and not active:
            new, trans = AlarmState.NORMAL, "RETURN"
        elif s is AlarmState.RTN_UNACK and active:
            new, trans = AlarmState.ACTIVE_UNACK, "ALARM"
        if new != s:
            al.state = new
            al.ts_changed = now
            ev = AlarmEvent(now, al.key, al.label, al.priority, trans,
                            new.value, al.value)
            events.append(ev)

    # -- operator actions -----------------------------------------------------
    def acknowledge(self, key: str) -> Optional[AlarmEvent]:
        al = self._alarms.get(key)
        if not al:
            return None
        now = time.time()
        if al.state is AlarmState.ACTIVE_UNACK:
            al.state = AlarmState.ACTIVE_ACK
        elif al.state is AlarmState.RTN_UNACK:
            al.state = AlarmState.NORMAL
        else:
            return None
        al.ts_changed = now
        ev = AlarmEvent(now, al.key, al.label, al.priority, "ACK", al.state.value, al.value)
        self.event_log.append(ev)
        if self._sink:
            self._sink(ev)
        return ev

    def acknowledge_all(self) -> list[AlarmEvent]:
        return [e for k in list(self._alarms) if (e := self.acknowledge(k))]

    def shelve(self, key: str, shelved: bool = True) -> Optional[AlarmEvent]:
        al = self._alarms.get(key)
        if not al:
            return None
        al.shelved = shelved
        now = time.time()
        if shelved:
            al.state = AlarmState.SHELVED
            trans = "SHELVE"
        else:
            al.state = (AlarmState.ACTIVE_UNACK if al.underlying else AlarmState.NORMAL)
            trans = "UNSHELVE"
        al.ts_changed = now
        ev = AlarmEvent(now, al.key, al.label, al.priority, trans, al.state.value, al.value)
        self.event_log.append(ev)
        if self._sink:
            self._sink(ev)
        return ev

    # -- queries --------------------------------------------------------------
    def active(self) -> list[Alarm]:
        out = [a for a in self._alarms.values() if a.state in ATTENTION]
        out.sort(key=lambda a: (a.priority, a.ts_changed))
        return out

    def unacked(self) -> list[Alarm]:
        return [a for a in self._alarms.values()
                if a.state in (AlarmState.ACTIVE_UNACK, AlarmState.RTN_UNACK)]

    def shelved(self) -> list[Alarm]:
        return [a for a in self._alarms.values() if a.shelved]

    def counts_by_priority(self) -> dict[int, int]:
        c: dict[int, int] = {}
        for a in self.active():
            c[a.priority] = c.get(a.priority, 0) + 1
        return c

    def all_alarms(self) -> list[Alarm]:
        return list(self._alarms.values())
