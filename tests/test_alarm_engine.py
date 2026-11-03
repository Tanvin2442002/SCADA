"""Unit tests for the pure-Python alarm engine (SPEC §5.3)."""
import time
import pytest

from alarms.engine import AlarmEngine, AlarmState
from core.reading import Reading, Quality


def R(tag, value, q=Quality.GOOD):
    return Reading(tag, value, q)


def make():
    events = []
    eng = AlarmEngine(event_sink=events.append)
    return eng, events


def test_analog_high_high_with_deadband():
    eng, events = make()
    key = "P2_PV:HH"  # limit 196, deadband 2
    # below limit -> normal
    eng.evaluate({"P2_PV": R("P2_PV", 100)})
    assert eng._alarms[key].state is AlarmState.NORMAL
    # cross 196 -> active-unack, one ALARM event
    eng.evaluate({"P2_PV": R("P2_PV", 196)})
    assert eng._alarms[key].state is AlarmState.ACTIVE_UNACK
    assert any(e.key == key and e.transition == "ALARM" for e in events)
    # drop to 195 (within deadband 196-2=194) -> stays active (no chatter)
    eng.evaluate({"P2_PV": R("P2_PV", 195)})
    assert eng._alarms[key].state is AlarmState.ACTIVE_UNACK
    # drop below 194 -> returns
    eng.evaluate({"P2_PV": R("P2_PV", 193)})
    assert eng._alarms[key].state is AlarmState.RTN_UNACK


def test_full_state_cycle_ack_paths():
    eng, _ = make()
    key = "P2_PV:H"  # limit 160
    eng.evaluate({"P2_PV": R("P2_PV", 10)})
    eng.evaluate({"P2_PV": R("P2_PV", 170)})
    assert eng._alarms[key].state is AlarmState.ACTIVE_UNACK
    # ack while active -> active-ack
    eng.acknowledge(key)
    assert eng._alarms[key].state is AlarmState.ACTIVE_ACK
    # clear while acked -> normal
    eng.evaluate({"P2_PV": R("P2_PV", 10)})
    assert eng._alarms[key].state is AlarmState.NORMAL


def test_return_before_ack_requires_ack():
    eng, _ = make()
    key = "P2_PV:H"
    eng.evaluate({"P2_PV": R("P2_PV", 10)})
    eng.evaluate({"P2_PV": R("P2_PV", 170)})     # active-unack
    eng.evaluate({"P2_PV": R("P2_PV", 10)})      # clears -> rtn-unack
    assert eng._alarms[key].state is AlarmState.RTN_UNACK
    eng.acknowledge(key)                          # ack -> normal
    assert eng._alarms[key].state is AlarmState.NORMAL


def test_digital_alarm_and_security_event():
    eng, events = make()
    eng.evaluate({"P2_AL_OFF": R("P2_AL_OFF", False)})
    assert eng._alarms["P2_AL_OFF"].state is AlarmState.NORMAL
    eng.evaluate({"P2_AL_OFF": R("P2_AL_OFF", True)})   # alarms disabled!
    assert eng._alarms["P2_AL_OFF"].state is AlarmState.ACTIVE_UNACK
    assert any(e.key == "P2_AL_OFF" for e in events)


def test_quality_alarms_bad_and_stale():
    eng, _ = make()
    eng.evaluate({"P2_HB_COUNTER": R("P2_HB_COUNTER", 5, Quality.BAD)})
    assert eng._alarms["PLC2_COMM"].state is AlarmState.ACTIVE_UNACK
    eng.evaluate({"P2_HB_COUNTER": R("P2_HB_COUNTER", 5, Quality.STALE)})
    assert eng._alarms["PLC2_STALE"].state is AlarmState.ACTIVE_UNACK


def test_shelve_suppresses_without_dropping():
    eng, events = make()
    key = "P2_STPF"
    eng.shelve(key, True)
    assert eng._alarms[key].state is AlarmState.SHELVED
    # condition goes active while shelved -> no ALARM annunciation event
    eng.evaluate({"P2_STPF": R("P2_STPF", True)})
    assert not any(e.transition == "ALARM" and e.key == key for e in events)
    # but underlying condition IS recorded (not dropped)
    assert eng._alarms[key].underlying is True
    # unshelve -> becomes active again
    eng.shelve(key, False)
    assert eng._alarms[key].state is AlarmState.ACTIVE_UNACK


def test_no_data_holds_state():
    eng, _ = make()
    key = "P2_PV:H"
    eng.evaluate({"P2_PV": R("P2_PV", 170)})
    assert eng._alarms[key].state is AlarmState.ACTIVE_UNACK
    eng.evaluate({})  # no reading -> must not change state
    assert eng._alarms[key].state is AlarmState.ACTIVE_UNACK


def test_active_sorted_by_priority():
    eng, _ = make()
    eng.evaluate({"P2_PV": R("P2_PV", 170), "P2_C_B": R("P2_C_B", True)})
    act = eng.active()
    prios = [a.priority for a in act]
    assert prios == sorted(prios)
