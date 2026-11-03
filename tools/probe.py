"""Read-only Modbus connectivity + address-mapping probe (writes NOTHING).

Run this when first connected to the PLC network to confirm the TM221 maps
%MWn to Modbus holding-register n (the assumption baked into tags.py). The four
PLC2 thresholds are known constants (50/130/160/196) and act as a fingerprint:
if registers 10-13 read back exactly those, the mapping is confirmed.

    python -m tools.probe          # both PLCs
    python -m tools.probe PLC2     # one

pymodbus 3.15 API: read_* are keyword-only with device_id=.
"""
import sys
from pymodbus.client import ModbusTcpClient

import config

EXPECT_PLC2_THRESHOLDS = [50, 130, 160, 196]


def read_hr(c, addr, count, dev):
    rr = c.read_holding_registers(addr, count=count, device_id=dev)
    return None if rr.isError() else rr.registers


def probe(plc: str):
    host = config.PLC_HOSTS[plc]
    print(f"\n=== {plc} @ {host}:{config.DEFAULT_PORT} ===")
    c = ModbusTcpClient(host, port=config.DEFAULT_PORT, timeout=config.CONNECT_TIMEOUT_S)
    if not c.connect():
        print("  COULD NOT CONNECT — check IP assignment, cabling, firewall.")
        return
    dev = config.DEFAULT_UNIT_ID
    hb = read_hr(c, 2, 1, dev)          # %MW2 heartbeat counter
    print(f"  heartbeat %MW2 = {hb}  (should grow between runs if scanning)")
    if plc == "PLC2":
        th = read_hr(c, 10, 4, dev)      # %MW10-13
        print(f"  thresholds %MW10-13 = {th}")
        if th == EXPECT_PLC2_THRESHOLDS:
            print("  ✅ MAPPING CONFIRMED — %MWn == register n. tags.py is correct.")
        else:
            print("  ⚠ MISMATCH — the TM221 uses an address offset.")
            print("    Send these numbers to adjust tags.py addresses.")
        print(f"  analog PV %MW102 = {read_hr(c, 102, 1, dev)}  (0-239)")
    c.close()


def main():
    targets = sys.argv[1:] or ["PLC1", "PLC2"]
    for plc in targets:
        if plc not in config.PLC_HOSTS:
            print(f"unknown PLC '{plc}' (known: {list(config.PLC_HOSTS)})")
            continue
        probe(plc)


if __name__ == "__main__":
    main()
