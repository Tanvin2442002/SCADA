"""Test-only Modbus TCP server fixture. This is a TEST HARNESS, not a product
simulation mode (SPEC §2 forbids the latter in the HMI itself). It lets the
poller be exercised against real Modbus traffic on localhost."""
import asyncio
import threading
import time
import warnings

warnings.filterwarnings("ignore")

from pymodbus.server import ModbusTcpServer
from pymodbus.datastore import (ModbusDeviceContext, ModbusServerContext,
                                ModbusSequentialDataBlock)


class TestPLC:
    """A localhost Modbus server with directly-addressable hr/coils.
    Block start=1 makes list index == Modbus address on pymodbus 3.15."""

    def __init__(self, host="127.0.0.1", port=15022, size=256):
        self.host, self.port = host, port
        self.hr = [0] * size
        self.co = [False] * size
        self._h = {}
        self._ready = threading.Event()
        self._thread = None

    def set_hr(self, addr, val): self.hr[addr] = val
    def set_co(self, addr, val): self.co[addr] = val

    def start(self):
        dev = ModbusDeviceContext(
            hr=ModbusSequentialDataBlock(1, self.hr),
            co=ModbusSequentialDataBlock(1, self.co),
            di=ModbusSequentialDataBlock(1, [False] * 8),
            ir=ModbusSequentialDataBlock(1, [0] * 8))
        ctx = ModbusServerContext(devices=dev, single=True)

        def run():
            async def _main():
                self._h["loop"] = asyncio.get_running_loop()
                srv = ModbusTcpServer(ctx, address=(self.host, self.port))
                self._h["srv"] = srv
                self._ready.set()
                await srv.serve_forever()
            try:
                asyncio.run(_main())
            except asyncio.CancelledError:
                pass

        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()
        self._ready.wait(5)
        time.sleep(0.3)
        return self

    def stop(self):
        srv, loop = self._h.get("srv"), self._h.get("loop")
        if srv and loop:
            try:
                asyncio.run_coroutine_threadsafe(srv.shutdown(), loop).result(5)
            except Exception:
                pass
