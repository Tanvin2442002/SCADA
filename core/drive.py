"""PLC1 drive decoding shared by every screen (SPEC §7).

Hardware: the selector knob feeds SPD1/2/3 -> latched SPEED1/2/3 (%MW0:X0-X2).
PLC1 then drives ONE of three 24 V outputs (%Q0.1/0.2/0.3) from ND1/2/3
(%MW1:X0-X2 = NEED1/2/3), each energising a relay that switches a separate
power supply (12 V / 15 V / 24 V) onto the turbine. ND1-3 are gated by
NOT STOP, NOT HSTP, NOT SIGF and the startup delay — so the knob position and
the relay actually closed can differ, and that difference matters.
"""
from __future__ import annotations

import config
from core.reading import Quality


def _word(readings: dict, name: str) -> int | None:
    r = readings.get(name)
    if r is None or r.value is None or r.quality is Quality.BAD:
        return None
    return int(r.value)


def _level(bits: int) -> int:
    # interlocked: at most one is set; highest wins if the PLC ever disagrees
    return 3 if bits & 4 else 2 if bits & 2 else 1 if bits & 1 else 0


def selector_level(readings: dict) -> int | None:
    """Knob position 0-3 (OFF/12/15/24 V) from %MW0 SPEED bits, or None."""
    w = _word(readings, "P1_STATUS")
    return None if w is None else _level(w)


def relay_level(readings: dict) -> int | None:
    """Which supply relay PLC1 is energising, 0 = all open, or None if unknown.
    From %MW1 NEED1-3; falls back to the ND1-3 coils."""
    w = _word(readings, "P1_NEED")
    if w is not None:
        return _level(w)
    coils = [readings.get(f"P1_ND{i}") for i in (1, 2, 3)]
    if all(c is not None and c.value is not None and c.quality is not Quality.BAD
           for c in coils):
        return _level(sum(1 << i for i, c in enumerate(coils) if c.value))
    return None


def supply_volts(level: int | None) -> float | None:
    return None if level is None else float(config.SELECTOR_VOLTS[level])


def hold_reason(readings: dict) -> str:
    """Why the relays are held open although the knob is set."""
    def on(n):
        r = readings.get(n)
        return r is not None and bool(r.value)
    if on("P1_HSTP"):
        return "hard-stop"
    if on("P1_STOP"):
        return "emergency stop"
    if on("P1_SIGF"):
        return "stale-data fault"
    if on("P1_DELAY") is False and readings.get("P1_DELAY") is not None:
        return "startup delay"
    return "interlock"
