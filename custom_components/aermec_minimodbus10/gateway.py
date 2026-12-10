"""Serialized MINIMODBUS10 Modbus access."""
from __future__ import annotations

import asyncio

from .protocol import (
    INDOOR_PRESENCE_COIL, OUTDOOR_PRESENCE_COIL,
    MAX_INDOOR_UNITS, MAX_OUTDOOR_UNITS, decode_indoor,
    indoor_word, indoor_coil, outdoor_word, outdoor_coil,
    MODE_WRITE, FAN_WRITE, signed_tenths, temperature_word,
)


class GatewayError(Exception):
    """Communication or validation failure."""


class Gateway:
    def __init__(self, client, slave: int, write_enabled: bool = False):
        if not 1 <= slave <= 247:
            raise ValueError("Modbus address must be 1..247")
        self.client = client
        self.slave = slave
        self.write_enabled = write_enabled
        self.lock = asyncio.Lock()
        self._last_request_end = None

    async def _request(self, method: str, address: int, *, count=None, values=None):
        if not self.client.connected and not await self.client.connect():
            raise GatewayError("Could not connect")
        kwargs = {"device_id": self.slave}
        if count is not None:
            kwargs["count"] = count
        if values is not None:
            kwargs["values"] = values
        loop = asyncio.get_running_loop()
        if self._last_request_end is not None:
            delay = 0.005 - (loop.time() - self._last_request_end)
            if delay > 0:
                await asyncio.sleep(delay)
        try:
            response = await getattr(self.client, method)(address, **kwargs)
        finally:
            self._last_request_end = loop.time()
        if response is None or response.isError():
            raise GatewayError(f"{method} at {address}: {response}")
        return response

    async def scan(self):
        """Read documented presence coils, not unpopulated unit registers."""
        async with self.lock:
            o = await self._request("read_coils", OUTDOOR_PRESENCE_COIL, count=MAX_OUTDOOR_UNITS)
            i = await self._request("read_coils", INDOOR_PRESENCE_COIL, count=MAX_INDOOR_UNITS)
            if len(o.bits) < MAX_OUTDOOR_UNITS or len(i.bits) < MAX_INDOOR_UNITS:
                raise GatewayError("Incomplete presence response")
            return ([n + 1 for n, b in enumerate(i.bits[:MAX_INDOOR_UNITS]) if b],
                    [n + 1 for n, b in enumerate(o.bits[:MAX_OUTDOOR_UNITS]) if b])

    async def update(self, indoors, outdoors):
        """Return one coherent snapshot; never retain stale values on failure."""
        async with self.lock:
            result = {"indoor": {}, "outdoor": {}}
            for unit in indoors:
                r = await self._request("read_holding_registers", indoor_word(unit, 102), count=17)
                status = decode_indoor(r.registers)
                c = await self._request("read_coils", indoor_coil(unit, 309), count=11)
                if len(c.bits) < 11:
                    raise GatewayError("Incomplete indoor diagnostic response")
                status.update(communication_error=c.bits[0], general_error=c.bits[10])
                result["indoor"][unit] = status
            for system in outdoors:
                r = await self._request("read_holding_registers", outdoor_word(system, 3303), count=6)
                c = await self._request("read_coils", outdoor_coil(system, 8488), count=12)
                if len(r.registers) < 6 or len(c.bits) < 12:
                    raise GatewayError("Incomplete outdoor response")
                t = signed_tenths(r.registers[4])
                result["outdoor"][system] = {
                    "running_indoor_count": r.registers[0],
                    "system_mode": r.registers[3],
                    "ambient_temperature": t if -35 <= t <= 155 else None,
                    "emergency_mode": r.registers[5],
                    "communication_error": c.bits[0],
                    "refrigerant_loss": c.bits[1],
                    "compressor_running": c.bits[6],
                    "general_error": c.bits[7],
                    "gateway_communication_error": c.bits[8],
                    "defrosting": c.bits[11],
                }
            return result

    async def write(self, unit: int, command: str, value):
        """Write only documented individual-unit registers using FC16."""
        if not self.write_enabled:
            raise GatewayError("Writes disabled in configuration")
        if command == "power":
            if not isinstance(value, bool):
                raise ValueError("Invalid power")
            word, raw = 102, 0xAA if value else 0x55
        elif command == "mode":
            if value not in MODE_WRITE:
                raise ValueError("Invalid mode")
            word, raw = 103, MODE_WRITE[value]
        elif command == "fan":
            if value not in FAN_WRITE:
                raise ValueError("Invalid fan speed")
            word, raw = 105, FAN_WRITE[value]
        elif command == "temperature":
            word, raw = 104, temperature_word(value)
        else:
            raise ValueError("Unsupported command")
        async with self.lock:
            await self._request("write_registers", indoor_word(unit, word), values=[raw])

    def close(self):
        self.client.close()
