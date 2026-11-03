"""Typed tag table for the Wind Turbine SCADA HMI.

Addresses are transcribed directly from SPEC §4 (PLC2) and SPEC §7 (PLC1) --
the confirmed, reverse-engineered register maps -- NOT guessed. Schneider
symbolic addresses are noted in each `desc`; the numeric `addr` is the Modbus
address using the TM221 convention documented in config.py:
    %MWi -> kind="hr",   addr=i
    %Mi  -> kind="coil", addr=i

Bit-in-word values (e.g. %MW0:X4) and %I/%Q points are NOT directly
Modbus-addressable as individual tags on the TM221, so this table reads the
containing status word (%MW0, %MW1) or the ladder-logic %M/%MW copy, and the
UI/alarm layer decodes the bits. Those words are flagged in `desc`.

Writable tags (IEC 62443 write whitelist, SPEC §2) are ONLY:
    PLC1 %MW4  (heartbeat)        PLC2 %MW4  (heartbeat)
    PLC1 %MW3  (hard-stop cascade)PLC2 %M1   (RES_HMI operator reset)
Nothing else may ever be written. The poller re-checks Tag.writable on every
write; the UI is never trusted alone (SPEC §5.2).
"""
from dataclasses import dataclass
from typing import Optional

import config


@dataclass
class Tag:
    name: str
    desc: str
    plc: str
    kind: str              # "hr" (holding register) or "coil"
    addr: int
    scale: float = 1.0
    unit: str = ""
    writable: bool = False
    ll: Optional[float] = None   # low-low
    l: Optional[float] = None    # low
    h: Optional[float] = None    # high
    hh: Optional[float] = None   # high-high
    deadband: float = 0.0
    priority: int = 2            # 1 = high, 2 = medium, 3 = low (ISA-18.2)
    label: str = ""              # operator-facing name (set below)


# Priority constants for readability.
PRI_HIGH, PRI_MED, PRI_LOW = 1, 2, 3


TAGS: list[Tag] = [
    # =====================================================================
    # PLC2 -- overcurrent monitor / alarm escalation (SPEC §4)
    # =====================================================================
    # --- Analog process value --------------------------------------------
    Tag("P2_PV", "%MW102: scan copy of %IW0.100 (4-20mA, 0-239) -- the value "
        "the threshold logic actually compares", "PLC2", "hr", 102,
        unit="raw", h=160, hh=196, deadband=2, priority=PRI_HIGH),
    Tag("P2_PV_COPY", "%MW1: copy of %IW0.100 taken each scan while AL_ON",
        "PLC2", "hr", 1, unit="raw"),

    # --- Heartbeat / liveness --------------------------------------------
    Tag("P2_HB_COUNTER", "%MW2: free-running scan heartbeat counter (wraps at "
        "32000); poll to confirm PLC is scanning, not frozen", "PLC2", "hr", 2),

    # --- Status / fault words --------------------------------------------
    Tag("P2_STATUS", "%MW0: bit-packed status word "
        "(CLH/CMH/CBH/CBBH + X4=CCEELF cartridge fault, X5=SIGF stale fault)",
        "PLC2", "hr", 0),
    Tag("P2_STPF_WORD", "%MW3: STPF stop-fault mirrored as 0/1 word",
        "PLC2", "hr", 3),

    # --- Threshold echoes (set once at startup) --------------------------
    Tag("P2_TH1", "%MW10: threshold 1 (=50)", "PLC2", "hr", 10),
    Tag("P2_TH2", "%MW11: threshold 2 (=130)", "PLC2", "hr", 11),
    Tag("P2_TH3", "%MW12: threshold 3 (=160)", "PLC2", "hr", 12),
    Tag("P2_TH4", "%MW13: threshold 4 (=196, ZAM max)", "PLC2", "hr", 13),

    # --- HMI heartbeat write target (SPEC §8) ----------------------------
    Tag("P2_HB_WRITE", "%MW4: HMI heartbeat write target -- must change within "
        "30s or SIGF trips. NOT an operator control.", "PLC2", "hr", 4,
        writable=True),

    # --- Alarm/tier coils -------------------------------------------------
    Tag("P2_AL_OFF", "%M0 (AL_OFF): alarms off -- never true unless forced "
        "externally (attack target, demo scenario 2)", "PLC2", "coil", 0,
        priority=PRI_HIGH),
    Tag("P2_AL_ON", "%M4 (AL_ON): alarms on, always-true by design "
        "(demo write target, scenario 2)", "PLC2", "coil", 4),
    Tag("P2_C_L", "%M81 (C_L): 'current low' tier active", "PLC2", "coil", 81,
        priority=PRI_LOW),
    Tag("P2_C_M", "%M82 (C_M): 'current medium' tier active", "PLC2", "coil", 82,
        priority=PRI_MED),
    Tag("P2_C_B", "%M83 (C_B): 'current big' tier active", "PLC2", "coil", 83,
        priority=PRI_HIGH),
    Tag("P2_ZAM", "%M20 (ZAM): max threshold (196) crossed; starts timer TM40",
        "PLC2", "coil", 20, priority=PRI_HIGH),
    Tag("P2_CURHF", "%M30 (CURHF): latched current-high alarm; clears only via "
        "RES_HMI", "PLC2", "coil", 30, priority=PRI_HIGH),
    Tag("P2_STPF", "%M50 (STPF): stop fault -- most severe "
        "(CURHF AND CCEELF AND SIGF)", "PLC2", "coil", 50, priority=PRI_HIGH),

    # --- Legitimate operator write ---------------------------------------
    Tag("P2_RES_HMI", "%M1 (RES_HMI): HMI-writable reset for latched CURHF "
        "(legitimate operator command)", "PLC2", "coil", 1, writable=True),

    # =====================================================================
    # PLC1 -- turbine side / interlocked 3-speed drive selector (SPEC §7)
    # =====================================================================
    # --- Status / mirror words -------------------------------------------
    Tag("P1_STATUS", "%MW0: X0-X2=SPEED1/2/3 (latched selects), X3=STOP, "
        "X4=HSTP hard-stop, X5=SIGF stale fault", "PLC1", "hr", 0),
    Tag("P1_NEED", "%MW1: X0-X2=NEED1/2/3, Modbus-friendly mirror of ND1-3",
        "PLC1", "hr", 1),

    # --- Heartbeat / liveness --------------------------------------------
    Tag("P1_HB_COUNTER", "%MW2: free-running heartbeat counter (wraps at 32000)",
        "PLC1", "hr", 2),

    # --- HMI write targets (SPEC §8) -------------------------------------
    Tag("P1_HSTP_TRIGGER", "%MW3: write >0 to force HSTP hard-stop -- "
        "overcurrent cascade from PLC2 STPF. HMI-driven interlock.",
        "PLC1", "hr", 3, writable=True),
    Tag("P1_HB_WRITE", "%MW4: HMI heartbeat write target -- must change within "
        "30s or SIGF trips. NOT an operator control.", "PLC1", "hr", 4,
        writable=True),

    # --- Drive-demand / permissive coils ---------------------------------
    Tag("P1_ND1", "%M81 (ND1): need drive 1", "PLC1", "coil", 81),
    Tag("P1_ND2", "%M82 (ND2): need drive 2", "PLC1", "coil", 82),
    Tag("P1_ND3", "%M83 (ND3): need drive 3", "PLC1", "coil", 83),
    Tag("P1_NO_STR", "%M50 (NO_STR): no drive demanded", "PLC1", "coil", 50),
    Tag("P1_SIGOK", "%M10 (SIGOK): %MW4 changed since last check", "PLC1",
        "coil", 10),
    Tag("P1_INCWD", "%M8 (INCWD): 2s heartbeat pulse (TM1 WDINCT)", "PLC1",
        "coil", 8),
    Tag("P1_DELAY", "%M40 (DELAY): startup delay permissive (TM8, 2s)", "PLC1",
        "coil", 40),
    Tag("P1_AL_ON", "%M4 (AL_ON): alarms on, always-true by design", "PLC1",
        "coil", 4),
    Tag("P1_AL_OFF", "%M0 (AL_OFF): alarms off -- attack target if forced",
        "PLC1", "coil", 0, priority=PRI_HIGH),
]


# --- Optional HMI-configured analog/control tags -----------------------------
# Added only when the operator has mapped a PLC register for them (see config).
if getattr(config, "VOLTAGE_REGISTER", None) is not None:
    TAGS.append(Tag(
        "P2_VOLTAGE",
        f"%MW{config.VOLTAGE_REGISTER}: copy of %IW0.101 (supply voltage, raw 0-10000 -> 0-30 V)",
        "PLC2", "hr", int(config.VOLTAGE_REGISTER),
        scale=float(config.VOLTAGE_SCALE), unit="V"))

if getattr(config, "SPEED_CMD_REGISTER", None) is not None:
    TAGS.append(Tag(
        "P1_SPEED_CMD",
        f"%MW{config.SPEED_CMD_REGISTER}: HMI supply selector request (0=OFF,1=12V,2=15V,3=24V)",
        "PLC1", "hr", int(config.SPEED_CMD_REGISTER), writable=True))


# --- Lookup helpers ----------------------------------------------------------
TAGS_BY_NAME: dict[str, Tag] = {t.name: t for t in TAGS}
WRITABLE: frozenset[str] = frozenset(t.name for t in TAGS if t.writable)


def tags_for(plc: str) -> list[Tag]:
    """All tags belonging to a PLC."""
    return [t for t in TAGS if t.plc == plc]


def get(name: str) -> Tag:
    return TAGS_BY_NAME[name]


def is_writable(name: str) -> bool:
    """Authoritative write-whitelist check (IEC 62443, SPEC §2/§5.2)."""
    t = TAGS_BY_NAME.get(name)
    return bool(t and t.writable)


# --- Derived status-word bits (SPEC §4/§7) -----------------------------------
# %MW0:Xn bits and %I/%Q points are not individually Modbus-addressable on the
# TM221, so the poller decodes them from the status word (%MW0) it already
# reads, emitting them as synthetic boolean Readings under these names. They are
# NOT in TAGS (not directly polled); they feed the alarm engine and overview.
# Format: synthetic_name -> (source_tag, bit_index, label)
DERIVED_BITS: dict[str, list[tuple[str, str, int, str]]] = {
    "PLC1": [
        ("P1_STOP", "P1_STATUS", 3, "Drive STOP latched (%MW0:X3)"),
        ("P1_HSTP", "P1_STATUS", 4, "Hard-stop HSTP active (%MW0:X4)"),
        ("P1_SIGF", "P1_STATUS", 5, "Stale-data fault SIGF (%MW0:X5)"),
    ],
    "PLC2": [
        ("P2_CCEELF", "P2_STATUS", 4, "Analog cartridge fault CCEELF (%MW0:X4)"),
        ("P2_SIGF", "P2_STATUS", 5, "Stale-data fault SIGF (%MW0:X5)"),
    ],
}


def derived_labels() -> dict[str, str]:
    out = {}
    for lst in DERIVED_BITS.values():
        for name, _src, _bit, label in lst:
            out[name] = label
    return out


# --- Digital alarm points (ISA-18.2) -----------------------------------------
# Boolean tags/derived-bits that annunciate when they reach `active_value`.
# Analog limit alarms come from each Tag's ll/l/h/hh instead (see engine).
# name -> (active_value, priority, label)
DIGITAL_ALARMS: dict[str, tuple[bool, int, str]] = {
    # PLC2 overcurrent escalation
    "P2_STPF":   (True, PRI_HIGH, "Generator Stop-Fault — most severe"),
    "P2_CURHF":  (True, PRI_HIGH, "Overcurrent Alarm (latched)"),
    "P2_ZAM":    (True, PRI_HIGH, "Generator Current — Max Threshold Exceeded"),
    "P2_CCEELF": (True, PRI_HIGH, "Current Sensor / Analog Cartridge Fault"),
    "P2_SIGF":   (True, PRI_HIGH, "PLC2 Stale-Data Fault (frozen)"),
    "P2_C_B":    (True, PRI_MED,  "Generator Current — High Tier"),
    "P2_AL_OFF": (True, PRI_HIGH, "PLC2 Alarm System DISABLED — security"),
    # PLC1 drive side
    "P1_HSTP":   (True, PRI_HIGH, "Turbine Hard-Stop Active"),
    "P1_SIGF":   (True, PRI_HIGH, "PLC1 Stale-Data Fault (frozen)"),
    "P1_STOP":   (True, PRI_MED,  "Turbine Drive Stopped"),
    "P1_AL_OFF": (True, PRI_HIGH, "PLC1 Alarm System DISABLED — security"),
    # Data-integrity (scenario 2): operator feed disagrees with truth feed.
    "P1_INTEGRITY": (True, PRI_HIGH, "Turbine (PLC1) Operator/Truth MISMATCH — possible MITM"),
    "P2_INTEGRITY": (True, PRI_HIGH, "Generator (PLC2) Operator/Truth MISMATCH — possible MITM"),
}


# --- Operator-facing names (SPEC audience = operators, not Modbus engineers) --
# Every tag/derived-bit gets a plain-language name shown in the HMI. The raw
# Schneider symbol + Modbus address stays in `Tag.desc` (tooltip / Diagnostics /
# engineer role). Names reflect the real function per SPEC §4/§7/§8.
FRIENDLY: dict[str, str] = {
    # ---- PLC2: generator-side overcurrent monitor ----
    "P2_PV": "Generator Current",
    "P2_PV_COPY": "Generator Current (scan copy)",
    "P2_HB_COUNTER": "PLC2 Scan Counter",
    "P2_STATUS": "PLC2 Status Word",
    "P2_STPF_WORD": "Generator Stop-Fault Flag",
    "P2_TH1": "Current Threshold 1 — Low",
    "P2_TH2": "Current Threshold 2",
    "P2_TH3": "Current Threshold 3 — High",
    "P2_TH4": "Current Threshold 4 — Max",
    "P2_HB_WRITE": "PLC2 Comms Watchdog Heartbeat",     # writable (auto)
    "P2_AL_OFF": "Alarm System Disabled",
    "P2_AL_ON": "Alarm System Enabled",
    "P2_C_L": "Current Tier — Low",
    "P2_C_M": "Current Tier — Medium",
    "P2_C_B": "Current Tier — High",
    "P2_ZAM": "Max Current Threshold Exceeded",
    "P2_CURHF": "Overcurrent Alarm (latched)",
    "P2_STPF": "Generator Stop-Fault",
    "P2_RES_HMI": "Overcurrent Alarm Reset",            # writable (operator)
    # ---- PLC1: turbine-side 3-speed drive ----
    "P1_STATUS": "PLC1 Status Word",
    "P1_NEED": "Drive Demand Word",
    "P1_HB_COUNTER": "PLC1 Scan Counter",
    "P1_HSTP_TRIGGER": "Turbine Hard-Stop Command",     # writable (interlock)
    "P1_HB_WRITE": "PLC1 Comms Watchdog Heartbeat",     # writable (auto)
    "P1_ND1": "Drive Speed 1 Demand",
    "P1_ND2": "Drive Speed 2 Demand",
    "P1_ND3": "Drive Speed 3 Demand",
    "P1_NO_STR": "No Drive Demanded",
    "P1_SIGOK": "Signal Fresh (watchdog OK)",
    "P1_INCWD": "Heartbeat Pulse",
    "P1_DELAY": "Startup Delay Active",
    "P1_AL_ON": "Alarm System Enabled",
    "P1_AL_OFF": "Alarm System Disabled",
    "P2_VOLTAGE": "Generator Voltage",
    "P1_SPEED_CMD": "Turbine Speed Command",
    # ---- derived status-word bits ----
    "P1_STOP": "Turbine Drive Stopped",
    "P1_HSTP": "Turbine Hard-Stop Active",
    "P1_SIGF": "PLC1 Stale-Data Fault",
    "P2_CCEELF": "Current Sensor / Cartridge Fault",
    "P2_SIGF": "PLC2 Stale-Data Fault",
}

# Stamp the operator name onto each Tag (keeps Tag.desc as the engineering ref).
for _t in TAGS:
    _t.label = FRIENDLY.get(_t.name, _t.name)


def display(name: str) -> str:
    """Operator-facing name for any tag or derived-bit name."""
    return FRIENDLY.get(name, name)


def eng_ref(name: str) -> str:
    """Engineering reference (Schneider symbol + PLC) for tooltips/diagnostics."""
    t = TAGS_BY_NAME.get(name)
    if t:
        sym = t.desc.split(":")[0].strip()
        return f"{t.plc}  {sym}"
    for plc, lst in DERIVED_BITS.items():
        for n, src, bit, _label in lst:
            if n == name:
                return f"{plc}  {src} bit"
    return name
