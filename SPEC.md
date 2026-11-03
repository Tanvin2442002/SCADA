# Wind Turbine SCADA HMI — Build Specification

Use this as full context for building the project. Read all of it before writing code.

## 1. What this is

A native desktop SCADA HMI for a small wind-turbine testbed used in an ICS/OT security teaching range at a military cybersecurity institute (MIST, Bangladesh). It is a real industry-style product, not a toy demo app — it will be shown to an audience and used to run **live cyberattack demonstrations against real PLCs**, not scripted simulations.

Two attack scenarios must be demonstrable through this app:

1. **Unauthorized PLC logic modification** — an attacker reprograms a PLC's ladder logic directly (outside this app). The HMI's job is to make the *consequence* visible: behavior no longer matching expectations, alarms firing, a clear before/after record.
2. **Forged data vs. real data** — an attacker performs a Modbus man-in-the-middle (ARP spoofing + packet rewriting, or a rogue proxy) between the HMI and a PLC, altering values in transit without touching the PLC's actual registers. The HMI must display **both** a potentially-compromised "operator" reading and an independently-sourced "truth" reading side by side, and flag any mismatch.

## 2. Hard constraints

- **No simulation mode.** All data must come from real PLCs over real Modbus TCP connections at all times. Do not build a simulator or "fake data" fallback.
- **Native desktop app**, not a web app. Built with **PySide6** (Qt for Python). Do not propose Electron or any browser-based approach.
- **Industry-standard practices required**, specifically:
- ISA-101 style screen design (neutral/grey palette, color reserved strictly for abnormal states, hierarchical screens: overview → area → device detail → diagnostics)
- ISA-18.2 / EEMUA 191 style alarm management (priorities, multiple alarm states — normal, active-unacknowledged, active-acknowledged, returned-unacknowledged, shelved — deadbands to prevent chatter, an alarm/event log)
- IEC 62443-informed security basics: a write whitelist (only explicitly flagged tags may ever be written), an audit log of every operator command, role awareness (operator vs engineer) even if login is added later
- **Modbus TCP via `pymodbus`** is the protocol. Do not use `modbus-serial` (that was from an earlier, abandoned Electron prototype) or invent a different protocol layer.
- Keep the **attack tooling (MITM proxy, ARP spoofing scripts) in a completely separate project/folder**, never inside the HMI codebase. The HMI only ever reads/writes Modbus; it never performs or simulates attacks itself.

## 3. Environment

- Development happens on Ubuntu (primary) and sometimes Windows; Python 3.12.
- Dependencies: `PySide6`, `pymodbus`, `pyqtgraph`, `pyyaml`.
- Project root: a fresh git repo, standard `.gitignore` for Python (`.venv/`, `__pycache__/`, `*.pyc`).

## 4. PLCs — real hardware, real addresses

Both are Schneider Modicon **TM221CE16T**, Modbus TCP server enabled on port 502, default unit ID.

| PLC | Role | IP |
| --- | --- | --- |
| PLC1 | Turbine side (exact ladder logic not yet documented — TBD, ask the user before inventing tag addresses) | 10.72.200.85 |
| PLC2 | Overcurrent monitor / alarm escalation (fully reverse-engineered from the `.smbp` project, see below) | 10.72.200.86 |

### PLC2 — confirmed register map (from actual ladder logic, not guessed)

PLC2 has a **TMC2AI2** analog input cartridge. The live process value comes from `%IW0.100` (4-20mA channel, scaled 0-239 by the project's custom scope). A second channel `%IW0.101` (0-10V, 0-10000) is configured but unused in the logic.

| Address | Symbol | Meaning | Notes |
| --- | --- | --- | --- |
| `%IW0.100` | — | Raw analog input (4-20mA, 0-239) | The real sensor reading |
| `%MW1`, `%MW102` | — | Copies of `%IW0.100` taken each scan while `AL_ON` is true | `%MW102` is what the threshold logic actually compares |
| `%MW10` | — | Threshold 1 = 50 | Set once at startup |
| `%MW11` | — | Threshold 2 = 130 | " |
| `%MW12` | — | Threshold 3 = 160 | " |
| `%MW13` | — | Threshold 4 = 196 | " |
| `%MW399` | — | Init-done marker (613 once set) | Internal only, not a tag |
| `%M0` | AL\_OFF | Alarms off | Logic always forces `AL_ON`=1 every scan; `AL_OFF` is its complement and in practice never true unless forced externally (e.g. via a Modbus write) — a deliberate attack target for demos |
| `%M4` | AL\_ON | Alarms on (always-true by design) | writable target for demo scenario 2 |
| `%M81` | C\_L | "Current Low" tier active | mutually exclusive with M82/M83 |
| `%M82` | C\_M | "Current Medium" tier active |  |
| `%M83` | C\_B | "Current Big" tier active |  |
| `%Q0.1`-`%Q0.4` | CL\_A/CM\_A/CB\_A/CBB\_A | Physical outputs mirroring the tiers |  |
| `%M20` | ZAM | Max threshold (196) crossed | starts timer TM40 |
| `%M30` | CURHF | Latched "current high" alarm | sets once ZAM stays true past TM40's preset; clears only via `%M1 (RES_HMI)` |
| `%MW0:X4` | CCEELF | Analog cartridge fault latch |  |
| `%MW0:X5` | SIGF | Stale/frozen-data fault | trips if `%MW4` doesn't change for the duration of timer TM11 — **note: `%MW4` is never written anywhere in PLC2's own program, so something external (likely this HMI) must write it as a heartbeat** |
| `%M50` | STPF | "Stop fault" — most severe | requires CURHF AND CCEELF AND SIGF all true (verify actual AND/OR topology visually in Machine Expert Basic before relying on this for anything safety-critical) |
| `%MW0` | — | Bit-packed status word (CLH/CMH/CBH/CBBH/CCEELF/SIGF as individual bits) | convenient single-register read for the HMI |
| `%MW3` | — | STPF mirrored as 0/1 word |  |
| `%MW2` | — | Free-running heartbeat counter, increments periodically, wraps at 32000 | poll this to confirm the PLC program is actually scanning, not frozen |
| `%M1` | RES\_HMI | HMI-writable reset for the latched CURHF alarm | the one legitimate write target besides any run/stop command |

Confirmed: PLC2's own ladder program has **no communication link to PLC1** — no READ\_VAR/WRITE\_VAR/SEND\_RECV blocks, no Modbus master config, empty remote-device list. Any relationship between the two PLCs must be established by this HMI app itself (reading both), not by PLC-to-PLC logic. PLC1's program has not been analyzed yet; do not invent addresses for it — ask the user for PLC1's `.smbp` or its confirmed tag list before wiring it in.

## 5. Required architecture

### 5.1 Data model

Every value flowing through the app is a `Reading`, never a raw number:

```python
from dataclasses import dataclass
from enum import Enum
import time

class Quality(Enum):
    GOOD = "good"
    STALE = "stale"
    BAD = "bad"

@dataclass
class Reading:
    tag: str
    value: float | bool | None
    quality: Quality = Quality.GOOD
    ts: float = 0.0
    def __post_init__(self):
        if self.ts == 0.0:
            self.ts = time.time()
```

Tags are a typed table, not scattered literals:

```python
from dataclasses import dataclass
from typing import Optional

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
    l:  Optional[float] = None   # low
    h:  Optional[float] = None   # high
    hh: Optional[float] = None   # high-high
    deadband: float = 0.0
    priority: int = 2
```

### 5.2 Dual-feed requirement (core to scenario 2)

The app must maintain **two independent Modbus poller threads per relevant PLC**:

- **Operator feed** — reads via whatever path the demo is routing through (direct to the PLC in normal operation, or through a MITM proxy IP when demonstrating spoofing). This is "what a real operator would see."
- **Truth feed** — reads the real PLC directly, on a path that bypasses the attack, always. This is the ground truth.

The UI shows both values per tag, side by side, with a visible mismatch indicator (color + banner) when they diverge beyond a small tolerance. This comparison engine is also what should be used to surface anomalies from scenario 1 (unauthorized logic changes) — if real PLC behavior stops matching expected relationships (e.g. a tag that should never go stale suddenly does, per PLC2's own `SIGF`/`%MW2` heartbeat), raise it the same way.

Each poller is a `QThread` emitting `dict[str, Reading]` via a Qt signal, never blocking the UI thread. Writes go through a thread-safe queue and are checked against each `Tag.writable` flag before being sent — never trust the UI layer alone to enforce this.

### 5.3 Alarm engine

Plain Python, no Qt dependency, so it's independently testable:

- Evaluates each `Reading` against its `Tag`'s `ll/l/h/hh` limits with `deadband` to prevent chatter.
- Tracks alarm state: normal → active-unacknowledged → active-acknowledged → returned-unacknowledged → normal.
- Every state transition is timestamped and appended to an event log (for the after-action review these demos need).
- Supports "shelved" (temporarily silenced) but never silently drops an alarm.

### 5.4 UI

ISA-101 layered screens:

| Level | Screen | Contents |
| --- | --- | --- |
| 1 | Overview | whole system at a glance, alarm count, link status for both PLCs |
| 2 | Turbine/process | the turbine graphic, dual operator/truth values, controls |
| 3 | Detail | per-tag trends, setpoints |
| 4 | Diagnostics | poller status, last-read timestamps, error counters |
| always | Alarm bar | top-priority active alarms, visible from every screen |

Palette: neutral/grey background, color used only for abnormal states (not decoration). No gradients, no 3D effects, no browser-style chrome.

### 5.5 Project structure

```
wind-scada/
├── config.py           # PLC IPs/ports, poll interval, timeouts
├── tags.py             # the Tag table (see model above)
├── core/
│   └── reading.py       # Reading + Quality
├── plc/
│   └── poller.py        # QThread Modbus poller, parameterized by target dict
├── alarms/
│   └── engine.py         # alarm state machine, no Qt
├── ui/
│   ├── main_window.py
│   ├── operator_view.py  # dual operator/truth display
│   ├── alarm_list.py
│   └── turbine_view.py
└── main.py
```

## 6. What to ask the user before proceeding

- PLC1's actual tag/address list (do not guess it — PLC2's map above was obtained by parsing the real `.smbp` XML, not assumed; PLC1 needs the same treatment)
- The physical meaning and real-world engineering range of PLC2's `%IW0.100` sensor (confirmed as a 4-20mA current-loop input, but what it measures and its mA-to-physical-unit scale is still unconfirmed)
- The IP/port the operator feed should target when a MITM proxy is active (this is set at demo time, not hardcoded)
- Timer presets for `TM40`, `TM10`, `TM11` on PLC2 if precise alarm timing matters (not yet extracted)

Build incrementally: project skeleton → tags/config → operator view UI (static) → real poller against PLC2 (the fully-documented one) → alarm engine → dual-feed/truth comparison → ISA-101 styling pass → event logging. Do not build a simulator at any point.

## 7. PLC1 — confirmed register map (from actual ladder logic)

PLC1 is purely digital (two analog channels exist on the hardware but are unused in the program). It implements an interlocked 3-speed drive selector.

| Address | Symbol | Meaning | Notes |
| --- | --- | --- | --- |
| `%I0.1` | SPD1 | Physical speed-1 select input |  |
| `%I0.2` | SPD2 | Physical speed-2 select input |  |
| `%I0.3` | SPD3 | Physical speed-3 select input |  |
| `%I0.4` | EMSTOP | Physical emergency stop input |  |
| `%MW0:X0-X2` | SPEED1/2/3 | Latched copies of the three select inputs |  |
| `%MW0:X3` | STOP | Latched from EMSTOP |  |
| `%M4` / `%M0` | AL\_ON / AL\_OFF | Same always-on/complement pattern as PLC2 | AL\_OFF forced externally is a demo target here too |
| `%MW3` | — | If `>0`, sets `HSTP` (hard stop) | No source for this in PLC1's own program — see §8 |
| `%MW0:X4` | HSTP | Hard-stop flag, driven by `%MW3 > 0` |  |
| `%M8` | INCWD | 2s pulse (TM1 `WDINCT`, preset 2s) | drives the heartbeat counter |
| `%MW2` | — | Free-running heartbeat counter, wraps at 32000 | same pattern as PLC2 |
| `%MW4` | — | Compared against stored mirror `%MW50`; must change within 30s (TM0 `TSIGF`, preset 30s) or `SIGF` trips | never written anywhere in PLC1's own program — external write required, see §8 |
| `%M10` | SIGOK | Set when `%MW4` has changed since last check |  |
| `%MW0:X5` | SIGF | Stale-data fault |  |
| `%M81/82/83` | ND1/ND2/ND3 | "Need drive 1/2/3" — gated by NOT STOP, NOT HSTP, NOT SIGF, and a startup delay |  |
| `%MW1:X0-X2` | NEED1/NEED2/NEED3 | Word-bit mirror of ND1-3, Modbus-friendly |  |
| `%M50` | NO\_STR | True when none of ND1-3 are active |  |
| `%M40` | DELAY | Startup delay permissive (TM8 `DELAYT`, preset 2s) |  |
| `%Q0.1/0.2/0.3` | STA2/STA3/(unnamed) | Physical outputs for the three selected speeds |  |

## 8. Critical cross-PLC finding — required HMI behavior

PLC1 and PLC2 share an identical watchdog template, with matching timer presets:

| Watchdog | PLC1 | PLC2 |
| --- | --- | --- |
| Heartbeat pulse period | 2s (`TM1`) | 2s (`TM10`) |
| Stale-data timeout | 30s (`TM0`) | 30s (`TM11`) |

Neither PLC ever writes its own `%MW4`. Both independently compare it against a stored mirror and raise a `SIGF` (stale-data) fault if it hasn't changed within 30 seconds. This confirms the HMI itself is required to periodically write a changing value into `%MW4` on both PLC1 and PLC2 — this must be a core, always-running background function of the app (a heartbeat writer ticking at least every 15-20s, not an optional feature), independent of whatever else the UI is doing. If this stops — app crash, lost connection, or an attacker blocking the write — both PLCs will independently flag a stale-signal fault within 30 seconds, which is itself a legitimate and useful failure mode to surface in the UI.

Separately, there is no Modbus master/READ\_VAR/WRITE\_VAR link between PLC1 and PLC2 in either program — confirmed on both sides now. The likely intended design, inferred from matching naming (not found explicitly coded): the HMI should read PLC2's `STPF`/`%MW3` (the overcurrent stop-fault) and, when set, write a nonzero value into PLC1's `%MW3` to cascade an overcurrent condition on the generator side into a hard stop on the drive side. Treat this as a legitimate interlock to implement, and note it is also a meaningful attack surface for the demo: if this HMI-mediated write is blocked or spoofed, the hard-stop cascade silently fails even though both PLCs individually look fine.

Update the tag tables in §4 to mark `%MW4` on both PLCs as writable-by-HMI (heartbeat, not an operator control), and `%MW3` on PLC1 as writable-by-HMI (hard-stop cascade from PLC2's STPF), clearly separated from any operator-facing writable tag like PLC2's `%M1 (RES_HMI)`.
