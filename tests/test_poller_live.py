"""End-to-end test of the Modbus poller against a real (localhost) Modbus
server — proves reads, scaling, derived bits, quality, write-whitelist and the
heartbeat writer over actual Modbus TCP (SPEC §5.2, §8)."""
import queue
import time
import warnings

import pytest

warnings.filterwarnings("ignore")

from tests._modbus_server import TestPLC
from plc.poller import ModbusPoller, PollerManager, WriteCommand, _client_factory
from core.reading import Quality
from core.logs import AuditLog
import config


@pytest.fixture
def plc2_server():
    srv = TestPLC(port=15030)
    # PLC2 datastore (addresses from SPEC §4)
    srv.set_hr(10, 50); srv.set_hr(11, 130); srv.set_hr(12, 160); srv.set_hr(13, 196)
    srv.set_hr(2, 1000)        # heartbeat counter
    srv.set_hr(102, 120)       # analog PV
    srv.set_hr(0, 1 << 5)      # status word: SIGF (bit5) set, CCEELF (bit4) clear
    srv.set_hr(3, 0)           # STPF word = 0
    srv.set_co(30, True)       # CURHF latched
    srv.set_co(4, True)        # AL_ON
    srv.start()
    yield srv
    srv.stop()


def _poller(host, port):
    tgt = {"name": "PLC2-truth-test", "plc": "PLC2", "feed": "truth",
           "host": host, "port": port, "unit": 1}
    return ModbusPoller(tgt, write_queue=queue.Queue(), primary=True,
                        audit=AuditLog("/tmp/_audit_test.log"))


def test_reads_decode_scale_and_derived_bits(plc2_server):
    p = _poller(plc2_server.host, plc2_server.port)
    c = _client_factory(plc2_server.host, plc2_server.port, 3)
    assert c.connect()
    r = p._poll_once(c, 1)
    c.close()
    assert r["P2_PV"].value == 120 and r["P2_PV"].quality is Quality.GOOD
    assert r["P2_TH1"].value == 50 and r["P2_TH4"].value == 196
    assert r["P2_CURHF"].value is True          # coil 30
    assert r["P2_AL_ON"].value is True          # coil 4
    assert r["P2_SIGF"].value is True           # derived %MW0:X5
    assert r["P2_CCEELF"].value is False        # derived %MW0:X4


def test_stale_when_counter_frozen(plc2_server):
    p = _poller(plc2_server.host, plc2_server.port)
    now_hr = {2: 1000}
    assert p._update_liveness(now_hr) is False          # baseline
    p._last_counter_ts -= 10                              # pretend 10s passed
    assert p._update_liveness(now_hr) is True            # frozen -> STALE


def test_write_whitelist_blocks_non_writable(plc2_server):
    p = _poller(plc2_server.host, plc2_server.port)
    c = _client_factory(plc2_server.host, plc2_server.port, 3)
    c.connect()
    # P2_CURHF (coil 30) is NOT writable -> must be rejected + audited, value unchanged
    p._execute_write(c, 1, WriteCommand("P2_CURHF", False))
    assert c.read_coils(30, count=1, device_id=1).bits[0] is True
    last = p._audit.recent()[-1].data
    assert last["tag"] == "P2_CURHF" and last["allowed"] is False
    # P2_RES_HMI (coil 1) IS writable -> goes through
    p._execute_write(c, 1, WriteCommand("P2_RES_HMI", True))
    assert c.read_coils(1, count=1, device_id=1).bits[0] is True
    assert p._audit.recent()[-1].data["allowed"] is True
    c.close()


def test_heartbeat_writes_mw4(plc2_server):
    p = _poller(plc2_server.host, plc2_server.port)
    c = _client_factory(plc2_server.host, plc2_server.port, 3)
    c.connect()
    assert c.read_holding_registers(4, count=1, device_id=1).registers[0] == 0
    p._maybe_heartbeat(c, 1)                   # first call always writes
    v = c.read_holding_registers(4, count=1, device_id=1).registers[0]
    assert v != 0 and p._last_hb_ts > 0
    c.close()


def test_heartbeat_always_changes_after_hmi_restart(plc2_server):
    """A freshly started HMI must still CHANGE %MW4 on its first write, even if
    the PLC already holds the value a naive counter would write (else the
    PLC's 30s SIGF timer is not reset and the fan stops)."""
    c = _client_factory(plc2_server.host, plc2_server.port, 3)
    c.connect()
    c.write_register(4, 1, device_id=1)        # left over from a previous run
    p = _poller(plc2_server.host, plc2_server.port)   # new HMI, counter at 0
    p._maybe_heartbeat(c, 1)
    assert c.read_holding_registers(4, count=1, device_id=1).registers[0] != 1
    p._last_hb_ts = 0                          # force the next interval
    before = c.read_holding_registers(4, count=1, device_id=1).registers[0]
    p._maybe_heartbeat(c, 1)
    assert c.read_holding_registers(4, count=1, device_id=1).registers[0] != before
    c.close()


def test_manager_submit_write_whitelist():
    mgr = PollerManager(audit=AuditLog("/tmp/_audit_test2.log"))
    assert mgr.submit_write("P2_AL_OFF", True) is False   # not writable
    assert mgr.submit_write("P2_RES_HMI", True) is True   # writable -> queued
    assert mgr.submit_write("P1_HSTP_TRIGGER", 1) is True
