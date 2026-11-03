"""Static configuration for the Wind Turbine SCADA HMI.

All connection parameters live here; nothing is hardcoded in the pollers.
There is NO simulation mode -- every target below is a real Modbus TCP
endpoint (SPEC §2, §4).

Modbus address convention (Schneider Modicon TM221CE16T):
  * %MWi  -> holding register, Modbus address = i   (FC 03 / 06 / 16)
  * %Mi   -> coil,             Modbus address = i   (FC 01 / 05 / 15)
  * unit/slave id = 1 (TM221 default)
%I/%Q/%IW words are NOT auto-mapped to fixed Modbus addresses on the TM221,
so this HMI reads their ladder-logic %MW/%M copies instead (see tags.py).
"""
from __future__ import annotations
import os
import sys
import configparser

# --- Modbus timing -----------------------------------------------------------
POLL_INTERVAL_S = 1.0        # how often each poller re-reads its tag set
CONNECT_TIMEOUT_S = 3.0      # TCP connect timeout
READ_TIMEOUT_S = 2.0         # per-request timeout
RECONNECT_BACKOFF_S = 2.0    # wait before reconnecting a dropped feed

# --- Heartbeat writer (SPEC §8) ----------------------------------------------
# Both PLCs raise SIGF (stale-data fault) if %MW4 is unchanged for 30s
# (TM0/TM11, preset 30s). The HMI MUST write a changing value well inside that
# window -- this is a core, always-running function, not optional.
# If it stops, SIGF trips and PLC1 drops every relay: the fan stops even with
# the knob at 12/15/24 V.
HEARTBEAT_INTERVAL_S = 10   # 3 writes per 30s window: survives a missed write
SIGF_TIMEOUT_S = 30         # PLC-side TM0/TM11 preset (for HMI warnings only)
HEARTBEAT_TAGS = {"PLC1": "P1_HB_WRITE", "PLC2": "P2_HB_WRITE"}

DEFAULT_PORT = 502
DEFAULT_UNIT_ID = 1          # TM221 default Modbus unit/slave id

# --- Real PLC endpoints (SPEC §4) --------------------------------------------
# These are the built-in DEFAULTS. They can be overridden at runtime by a
# `settings.ini` placed next to the app (or next to the .exe when packaged) --
# so the PLC addresses can be changed without editing code or rebuilding.
PLC_HOSTS = {
    "PLC1": "12.8.201.11",  # turbine side / 3-speed drive selector
    "PLC2": "12.8.201.12",  # overcurrent monitor / alarm escalation
}
PLC_PORTS = {"PLC1": DEFAULT_PORT, "PLC2": DEFAULT_PORT}


def _app_dir() -> str:
    """Folder to look for settings.ini: next to the .exe when frozen by
    PyInstaller, otherwise this project folder."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def _load_settings() -> None:
    """Override PLC hosts/ports from settings.ini if one is found. Missing file
    or bad values just leave the defaults above in place (the app still runs)."""
    for folder in (_app_dir(), os.getcwd()):
        path = os.path.join(folder, "settings.ini")
        if not os.path.isfile(path):
            continue
        cp = configparser.ConfigParser()
        try:
            cp.read(path)
            if cp.has_section("plc"):
                g = cp["plc"]
                PLC_HOSTS["PLC1"] = g.get("plc1_host", PLC_HOSTS["PLC1"]).strip()
                PLC_HOSTS["PLC2"] = g.get("plc2_host", PLC_HOSTS["PLC2"]).strip()
                PLC_PORTS["PLC1"] = g.getint("plc1_port", fallback=PLC_PORTS["PLC1"])
                PLC_PORTS["PLC2"] = g.getint("plc2_port", fallback=PLC_PORTS["PLC2"])
        except Exception:
            pass        # malformed ini -> keep defaults
        return          # first file found wins


_load_settings()

# --- Dual-feed targets (SPEC §5.2) -------------------------------------------
# Each relevant PLC gets TWO independent poller targets:
#   truth    -- ALWAYS the real PLC directly; bypasses any attack path.
#   operator -- what a real operator would see; normally direct, but at demo
#               time may be pointed at a MITM proxy via env vars (set at demo
#               time per SPEC §6, never committed/hardcoded).
def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


TARGETS = [
    {"name": "PLC1-truth", "plc": "PLC1", "feed": "truth",
     "host": PLC_HOSTS["PLC1"], "port": PLC_PORTS["PLC1"], "unit": DEFAULT_UNIT_ID},
    {"name": "PLC1-operator", "plc": "PLC1", "feed": "operator",
     "host": _env("OP_PLC1_HOST", PLC_HOSTS["PLC1"]),
     "port": int(_env("OP_PLC1_PORT", str(PLC_PORTS["PLC1"]))),
     "unit": DEFAULT_UNIT_ID},
    {"name": "PLC2-truth", "plc": "PLC2", "feed": "truth",
     "host": PLC_HOSTS["PLC2"], "port": PLC_PORTS["PLC2"], "unit": DEFAULT_UNIT_ID},
    {"name": "PLC2-operator", "plc": "PLC2", "feed": "operator",
     "host": _env("OP_PLC2_HOST", PLC_HOSTS["PLC2"]),
     "port": int(_env("OP_PLC2_PORT", str(PLC_PORTS["PLC2"]))),
     "unit": DEFAULT_UNIT_ID},
]

# Operator-vs-truth divergence tolerance (SPEC §5.2, scenario 2). Beyond this
# (per tag, after scaling) the UI flags a mismatch.
MISMATCH_TOLERANCE = 1.0

# Whether the OPERATOR sees any data-integrity / possible-MITM alerts in the HMI
# (the alarm-bar INTEGRITY badge, the P1/P2_INTEGRITY alarms, the Key Signals
# per-row "PLC reads…" cross-check + verdict pill, and the Diagnostics banner).
# The dual truth/operator feed still runs regardless; this only controls whether
# divergence is surfaced to the operator. Off here because MITM detection is
# handled outside this HMI.
SHOW_INTEGRITY_ALARMS = False

# --- Role awareness (IEC 62443 basics, SPEC §2) ------------------------------
# Login may be added later; roles exist now so the write path can be gated.
ROLES = ("operator", "engineer")
DEFAULT_ROLE = "operator"

# Audit log of every operator command (SPEC §2).
AUDIT_LOG_PATH = "audit.log"

# Alarm event log (ISA-18.2 after-action review).
EVENT_LOG_PATH = "events.log"


# --- Analog gauge sources (ammeter / voltmeter) ------------------------------
# Generator CURRENT — confirmed: PLC2 %MW102, raw scope 0-239 (SPEC §4). The
# real mA->engineering scale is still unconfirmed (SPEC §6), so the ammeter
# shows raw units until you set a scale.
CURRENT_RANGE = (0, 239)
CURRENT_WARN = 160        # matches PLC2 "current big" tier / %MW12
CURRENT_ALARM = 196       # matches ZAM max threshold / %MW13

# Generator VOLTAGE — PLC2 %IW0.101 is a 0-10V channel (raw 0-10000) that the
# PLC program does NOT copy to any Modbus register. To show it: copy %IW0.101
# to a spare %MW in PLC2 and put that %MW index here. Until then the voltmeter
# shows the voltage of the supply whose relay PLC1 is energising (labelled as
# "from relay", never as a measurement).
# The supply goes up to 24 V, so the meter spans 0-30 V. Set VOLTAGE_SCALE so
# raw * scale = real volts (e.g. a 1:3 divider into the 0-10V input reading raw
# 0-10000 -> 0.003).
VOLTAGE_REGISTER = None   # e.g. 103  -> reads %MW103
VOLTAGE_SCALE = 0.003     # raw 0-10000 -> 0-30 V (adjust to your divider)
VOLTAGE_RANGE = (0, 30)   # volts

# --- Selector knob -> relays -> power supplies (PLC1) -------------------------
# The physical 4-position knob: 0 = OFF, 1 = 12 V, 2 = 15 V, 3 = 24 V.
# PLC1 answers with a 24 V output (%Q0.1/0.2/0.3, from ND1-3) that energises ONE
# of three relays; each relay switches its own supply onto the turbine.
SELECTOR_VOLTS = {0: 0, 1: 12, 2: 15, 3: 24}
SELECTOR_LABELS = {0: "OFF", 1: "12 V", 2: "15 V", 3: "24 V"}
RELAY_NAMES = {1: "K1", 2: "K2", 3: "K3"}           # relay per supply
RELAY_OUTPUTS = {1: "%Q0.1", 2: "%Q0.2", 3: "%Q0.3"}  # PLC1 output per relay
VOLTAGE_TOLERANCE = 1.5   # |measured - nominal| above this flags the meter amber

# --- Turbine speed command (HMI -> PLC1) -------------------------------------
# PLC1 selects speed from physical inputs SPD1/2/3 and has NO Modbus-writable
# speed register today (SPEC §7). To drive speed from the GUI, add a
# speed-request %MW to PLC1's program and set its index here (0=stop,1,2,3).
SPEED_CMD_REGISTER = None  # e.g. 5 -> writes %MW5
