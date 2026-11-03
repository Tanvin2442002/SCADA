"""Modbus TCP poller layer (SPEC §5.2, §8). Real Modbus only — no simulation.

ModbusPoller  -- one QThread per target (a PLC+feed). Reads that PLC's tags,
                 decodes derived status bits, assigns Quality, and emits
                 dict[str, Reading] via a Qt signal without ever blocking the
                 UI thread. The "primary" (truth) poller for each PLC also:
                   * writes a changing %MW4 heartbeat every HEARTBEAT_INTERVAL_S
                     so the PLC never trips SIGF (always-on, SPEC §8);
                   * drains the write queue, re-checking tags.is_writable()
                     before every write (IEC 62443 whitelist, never trusting
                     the UI alone).
PollerManager -- builds the pollers from config.TARGETS, routes their signals,
                 owns the write queue + audit log, and implements the HMI-
                 mediated overcurrent interlock (PLC2 STPF -> PLC1 %MW3, §8).

pymodbus 3.15 API: read_*/write_* are keyword-only with device_id=.
"""
from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass
from typing import Any, Optional

from PySide6.QtCore import QThread, QObject, Signal

from pymodbus.client import ModbusTcpClient

import config
import tags as tagmod
from core.reading import Reading, Quality
from core.logs import AuditLog

# A PLC is considered frozen (STALE) if its free-running %MW2 heartbeat counter
# has not advanced within this window — well inside the PLCs' own 30s SIGF.
STALE_TIMEOUT_S = 6.0


@dataclass
class WriteCommand:
    tag: str
    value: Any
    role: str = config.DEFAULT_ROLE
    source: str = "ui"


def _client_factory(host: str, port: int, timeout: float) -> ModbusTcpClient:
    """Isolated so tests can point pollers at a local Modbus test server."""
    return ModbusTcpClient(host, port=port, timeout=timeout)


def _contiguous_blocks(addrs: list[int], max_gap: int = 8, max_len: int = 100):
    """Group sorted addresses into (start, count) read blocks, bridging small
    gaps to cut the number of Modbus requests."""
    if not addrs:
        return []
    addrs = sorted(set(addrs))
    blocks = []
    start = prev = addrs[0]
    for a in addrs[1:]:
        if a - prev <= max_gap and (a - start + 1) <= max_len:
            prev = a
        else:
            blocks.append((start, prev - start + 1))
            start = prev = a
    blocks.append((start, prev - start + 1))
    return blocks


class ModbusPoller(QThread):
    readings_ready = Signal(str, str, dict)   # target_name, feed, {tag: Reading}
    status_changed = Signal(dict)             # diagnostics snapshot

    def __init__(self, target: dict, write_queue: Optional[queue.Queue] = None,
                 primary: bool = False, audit: Optional[AuditLog] = None,
                 parent: QObject | None = None):
        super().__init__(parent)
        self.target = target
        self.name = target["name"]
        self.plc = target["plc"]
        self.feed = target["feed"]
        self.primary = primary
        self._wq = write_queue
        self._audit = audit
        self._stop = threading.Event()

        self._tags = tagmod.tags_for(self.plc)
        self._hr = [t for t in self._tags if t.kind == "hr"]
        self._coil = [t for t in self._tags if t.kind == "coil"]
        self._hr_blocks = _contiguous_blocks([t.addr for t in self._hr])
        self._coil_blocks = _contiguous_blocks([t.addr for t in self._coil])
        self._derived = tagmod.DERIVED_BITS.get(self.plc, [])

        # liveness / diagnostics
        self._last_counter: Optional[int] = None
        self._last_counter_ts = 0.0
        self._errors = 0
        self._last_ok_ts = 0.0
        self._hb_value = 0
        self._last_hb_ts = 0.0

    # -- lifecycle ------------------------------------------------------------
    def stop(self):
        self._stop.set()

    def run(self):
        dev = self.target["unit"]
        client = _client_factory(self.target["host"], self.target["port"],
                                 config.READ_TIMEOUT_S)
        while not self._stop.is_set():
            t0 = time.time()
            connected = client.connect()
            if not connected:
                self._errors += 1
                self._emit_bad("connect failed")
                self._emit_status(False)
                self._wait(config.RECONNECT_BACKOFF_S)
                continue
            try:
                readings = self._poll_once(client, dev)
                if self.primary:
                    self._maybe_heartbeat(client, dev)
                    self._drain_writes(client, dev)
                self.readings_ready.emit(self.name, self.feed, readings)
                self._last_ok_ts = time.time()
                self._emit_status(True)
            except Exception as exc:                      # comms hiccup
                self._errors += 1
                self._emit_bad(f"{type(exc).__name__}: {exc}")
                self._emit_status(False)
                try:
                    client.close()
                except Exception:
                    pass
            self._wait(max(0.0, config.POLL_INTERVAL_S - (time.time() - t0)))
        try:
            client.close()
        except Exception:
            pass

    def _wait(self, secs: float):
        self._stop.wait(secs)

    # -- reading --------------------------------------------------------------
    def _poll_once(self, client, dev) -> dict[str, Reading]:
        raw_hr: dict[int, int] = {}
        for start, count in self._hr_blocks:
            rr = client.read_holding_registers(start, count=count, device_id=dev)
            if rr.isError():
                raise IOError(f"read_holding_registers@{start}: {rr}")
            for i, v in enumerate(rr.registers):
                raw_hr[start + i] = v
        raw_co: dict[int, bool] = {}
        for start, count in self._coil_blocks:
            rr = client.read_coils(start, count=count, device_id=dev)
            if rr.isError():
                raise IOError(f"read_coils@{start}: {rr}")
            for i, b in enumerate(rr.bits[:count]):
                raw_co[start + i] = bool(b)

        stale = self._update_liveness(raw_hr)
        q = Quality.STALE if stale else Quality.GOOD
        now = time.time()
        out: dict[str, Reading] = {}
        for t in self._hr:
            v = raw_hr.get(t.addr)
            val = None if v is None else v * t.scale
            out[t.name] = Reading(t.name, val, q if v is not None else Quality.BAD, now)
        for t in self._coil:
            b = raw_co.get(t.addr)
            out[t.name] = Reading(t.name, b, q if b is not None else Quality.BAD, now)
        # derived status-word bits
        for name, src, bit, _label in self._derived:
            sv = raw_hr.get(tagmod.get(src).addr)
            val = None if sv is None else bool(sv & (1 << bit))
            out[name] = Reading(name, val, q if sv is not None else Quality.BAD, now)
        return out

    def _update_liveness(self, raw_hr: dict[int, int]) -> bool:
        """STALE when the PLC's %MW2 heartbeat counter stops advancing."""
        hb_tag = "P1_HB_COUNTER" if self.plc == "PLC1" else "P2_HB_COUNTER"
        addr = tagmod.get(hb_tag).addr
        cur = raw_hr.get(addr)
        now = time.time()
        if cur is None:
            return False
        if self._last_counter is None or cur != self._last_counter:
            self._last_counter = cur
            self._last_counter_ts = now
            return False
        return (now - self._last_counter_ts) > STALE_TIMEOUT_S

    def _emit_bad(self, _reason: str):
        now = time.time()
        out = {}
        for t in self._tags:
            out[t.name] = Reading(t.name, None, Quality.BAD, now)
        for name, *_ in self._derived:
            out[name] = Reading(name, None, Quality.BAD, now)
        self.readings_ready.emit(self.name, self.feed, out)

    # -- writes (primary only) ------------------------------------------------
    def _maybe_heartbeat(self, client, dev):
        now = time.time()
        if now - self._last_hb_ts < config.HEARTBEAT_INTERVAL_S:
            return
        hb_tag = tagmod.get(config.HEARTBEAT_TAGS[self.plc])
        # Base the next value on what the PLC holds NOW, so every write is a real
        # change even right after an HMI restart (the PLC only resets its 30s
        # SIGF timer when %MW4 differs from its stored mirror).
        try:
            cur = client.read_holding_registers(hb_tag.addr, count=1, device_id=dev)
            if not cur.isError():
                self._hb_value = int(cur.registers[0])
        except Exception:
            pass
        self._hb_value = (self._hb_value + 1) % 30000
        rr = client.write_register(hb_tag.addr, self._hb_value, device_id=dev)
        if not rr.isError():
            self._last_hb_ts = now

    def _drain_writes(self, client, dev):
        if self._wq is None:
            return
        while True:
            try:
                cmd: WriteCommand = self._wq.get_nowait()
            except queue.Empty:
                return
            if cmd.tag not in {t.name for t in self._tags}:
                continue  # not this PLC
            self._execute_write(client, dev, cmd)

    def _execute_write(self, client, dev, cmd: WriteCommand):
        # Authoritative whitelist re-check — never trust the UI (SPEC §5.2).
        if not tagmod.is_writable(cmd.tag):
            if self._audit:
                self._audit.write_attempt(cmd.tag, cmd.value, cmd.role, cmd.source,
                                          allowed=False, detail="not in write whitelist")
            return
        tag = tagmod.get(cmd.tag)
        try:
            if tag.kind == "coil":
                rr = client.write_coil(tag.addr, bool(cmd.value), device_id=dev)
            else:
                rr = client.write_register(tag.addr, int(cmd.value), device_id=dev)
            ok = not rr.isError()
            detail = "" if ok else str(rr)
        except Exception as exc:
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        if self._audit:
            self._audit.write_attempt(cmd.tag, cmd.value, cmd.role, cmd.source,
                                      allowed=True, ok=ok, detail=detail)

    # -- diagnostics ----------------------------------------------------------
    def _emit_status(self, connected: bool):
        self.status_changed.emit({
            "target": self.name, "plc": self.plc, "feed": self.feed,
            "host": self.target["host"], "port": self.target["port"],
            "connected": connected, "errors": self._errors,
            "last_ok_ts": self._last_ok_ts, "primary": self.primary,
            "hb_counter": self._last_counter,
            "last_hb_write_ts": self._last_hb_ts if self.primary else None,
        })


class PollerManager(QObject):
    """Owns all pollers, the write queue, audit log, and cross-PLC interlock."""

    readings_ready = Signal(str, str, dict)
    status_changed = Signal(dict)

    def __init__(self, parent: QObject | None = None,
                 audit: Optional[AuditLog] = None):
        super().__init__(parent)
        self.audit = audit or AuditLog(config.AUDIT_LOG_PATH)
        self._queues: dict[str, queue.Queue] = {}   # plc -> write queue
        self.pollers: list[ModbusPoller] = []
        self._interlock_latched = False

        # one write queue per PLC, owned by that PLC's primary (truth) poller
        primary_seen: set[str] = set()
        for tgt in config.TARGETS:
            plc = tgt["plc"]
            is_primary = tgt["feed"] == "truth" and plc not in primary_seen
            if is_primary:
                primary_seen.add(plc)
                self._queues.setdefault(plc, queue.Queue())
            p = ModbusPoller(tgt, write_queue=self._queues.get(plc) if is_primary else None,
                             primary=is_primary, audit=self.audit, parent=self)
            p.readings_ready.connect(self._on_readings)
            p.status_changed.connect(self.status_changed)
            self.pollers.append(p)

    def start_all(self):
        for p in self.pollers:
            p.start()

    def stop_all(self):
        for p in self.pollers:
            p.stop()
        for p in self.pollers:
            p.wait(2000)

    def submit_write(self, tag: str, value: Any, role: str = config.DEFAULT_ROLE,
                     source: str = "ui") -> bool:
        """Queue a write to the owning PLC's direct (truth) connection. Returns
        False and audits the rejection if the tag is not writable."""
        if not tagmod.is_writable(tag):
            self.audit.write_attempt(tag, value, role, source, allowed=False,
                                     detail="rejected at submit (not writable)")
            return False
        plc = tagmod.get(tag).plc
        q = self._queues.get(plc)
        if q is None:
            return False
        q.put(WriteCommand(tag, value, role, source))
        return True

    def _on_readings(self, target_name: str, feed: str, readings: dict):
        # Overcurrent interlock (§8): when PLC2's stop-fault is set on the truth
        # feed, cascade a hard stop to PLC1 by writing a nonzero %MW3.
        if feed == "truth" and readings.get("P2_STPF") is not None:
            self._run_interlock(readings)
        self.readings_ready.emit(target_name, feed, readings)

    def _run_interlock(self, readings: dict):
        stpf = readings.get("P2_STPF")
        active = bool(stpf and stpf.value)
        if active and not self._interlock_latched:
            self._interlock_latched = True
            self.submit_write("P1_HSTP_TRIGGER", 1, role="system", source="interlock")
        elif not active and self._interlock_latched:
            self._interlock_latched = False
            self.submit_write("P1_HSTP_TRIGGER", 0, role="system", source="interlock")
