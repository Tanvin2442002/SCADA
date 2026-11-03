# Wind Turbine SCADA HMI

Native desktop SCADA HMI (PySide6) for a wind-turbine ICS/OT security teaching
range (MIST). Reads two real Schneider **TM221CE16T** PLCs over **Modbus TCP**
and is built to run live attack demonstrations against real hardware.

**No simulation mode.** All data comes from real PLCs over real Modbus TCP
(SPEC §2). The only Modbus *server* in this repo is a test fixture under
`tests/`, never a product data source.

## PLCs (SPEC §4/§7)
- **PLC1** `10.72.200.85` — turbine side, interlocked 3-speed drive selector
- **PLC2** `10.72.200.86` — overcurrent monitor / alarm escalation

## Capabilities
- **Dual feed** per PLC — an *operator* feed (what a real operator sees, routable
  through a MITM proxy at demo time) beside an independent *truth* feed; any
  divergence is flagged and raised as an integrity alarm (attack scenario 2).
- **Alarm engine** — ISA-18.2 state machine (normal → active-unack → active-ack
  → returned-unack), deadbands, shelving, full event log. Pure Python, no Qt.
- **Heartbeat writer** — always-on `%MW4` write to both PLCs every 10s
  (read current value, write +1, so every write is a real change even after an
  HMI restart). Without it each PLC trips its 30s stale-data fault (SIGF); on
  PLC1 that opens every supply relay and the fan stops whatever the knob says.
  Shown on the Overview as **PLC1/PLC2 Watchdog: FED / LATE / NOT FED / TRIPPED**.
- **Overcurrent interlock** — mirrors PLC2 `STPF` to PLC1 `%MW3` hard-stop (§8).
- **Security basics (IEC 62443)** — write whitelist enforced in the poller (not
  the UI), command audit log, operator/engineer role awareness.
- **ISA-101 UI** — neutral grey; colour reserved strictly for abnormal states.
  Overview → Process (live turbine + dual feed) → Detail (trends) → Diagnostics,
  with an always-on alarm bar.

## Operator controls (GUI-first)
Operators work through named controls, never Modbus addresses (addresses live in
tooltips and the engineer Diagnostics screen). The Process screen has:
- **Ammeter** — live generator current (`%MW102`, 0–239; warn 160, alarm 196).
- **Power path** (turbine panel) — the real drive wiring: the selector knob
  feeds PLC1, which puts 24 V on ONE output (ND1-3 → `%Q0.1/0.2/0.3`) to energise
  relay K1 / K2 / K3, switching the 12 V / 15 V / 24 V supply onto the turbine.
  The closed relay and its path are drawn live with flowing current. Because
  ND1-3 are gated by hard-stop, E-stop, stale-data fault and the startup delay,
  the knob can be at 24 V while every relay is open — shown as **HELD OFF** with
  the reason. The rotor speed follows the closed relay, not the knob.
- **Voltmeter** — 0–30 V with the 12 / 15 / 24 V supplies marked. With no
  voltage sensor mapped, the needle shows the supply whose relay is closed,
  tagged **FROM RELAY STATE** (switched-in supply, not a measurement). To measure
  it: copy `%IW0.101` to a spare `%MW` in PLC2 and set `VOLTAGE_REGISTER` (and
  `VOLTAGE_SCALE` for your divider) in `config.py`; the needle then shows the
  measured volts and turns amber if they differ from the closed relay's supply
  by more than `VOLTAGE_TOLERANCE` (e.g. a dead supply or welded relay).
- **Supply selector knob** — 4 positions: OFF / 12 V / 15 V / 24 V (PLC1
  SPEED1/2/3). It always mirrors the real knob position read from PLC1. Turning
  it from the screen needs a speed-request `%MW` in PLC1 and
  `SPEED_CMD_REGISTER` in `config.py`; view-only until then.
- **Key signals** — the Process screen lists only the 7 signals an operator acts
  on, in plain words, each checked against the truth feed ("✓ verified" or
  "⚠ PLC reads …"). The full every-register table lives under
  Diagnostics → All Signals.

## Install & run
```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python main.py
```
At demo time, point the operator feed at a MITM proxy without touching code:
```bash
OP_PLC2_HOST=10.72.200.90 OP_PLC2_PORT=502 python main.py
```

## Verify PLC address mapping (do this once at the hardware)
`tags.py` assumes the TM221 maps `%MWn` to Modbus register `n`. Confirm with the
read-only probe (writes nothing):
```bash
python -m tools.probe PLC2   # expect thresholds %MW10-13 = [50,130,160,196]
```

## Tests
```bash
PYTHONPATH=. pytest tests/ -q      # alarm engine + live poller vs local server
```

## Layout
```
config.py          endpoints, timing, dual-feed targets, heartbeat, roles
tags.py            typed Tag table (addresses from SPEC §4/§7) + alarm metadata
core/reading.py    Reading + Quality value model
core/logs.py       audit log (writes) + event log (alarms), JSONL
plc/poller.py      QThread Modbus pollers, write queue, heartbeat, interlock
alarms/engine.py   ISA-18.2 alarm state machine (pure Python)
ui/                ISA-101 screens: overview, operator(dual), turbine, trends,
                   diagnostics, alarm_list, shared widgets + style
tools/probe.py     read-only connectivity / mapping check
main.py            entry point
```
