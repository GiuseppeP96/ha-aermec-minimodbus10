"""Serialized MINIMODBUS10 Modbus access."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from .modbus_line import ModbusLine
from .protocol import (
    INDOOR_PRESENCE_COIL, OUTDOOR_PRESENCE_COIL,
    MAX_INDOOR_UNITS, MAX_OUTDOOR_UNITS, decode_indoor,
    indoor_word, indoor_coil, outdoor_word, outdoor_coil,
    MODE_WRITE, FAN_WRITE, signed_tenths, temperature_word,
)

_LOGGER = logging.getLogger(__name__)

# The gateway needs at least 5 ms between two requests (manual, note 37).
MIN_GAP = 0.005


# Protocol limits: 127 words per read (manual 4.5.5); coil reads are kept at the
# 128 bits already used by the presence scan, since no maximum is documented.
MAX_WORDS_PER_READ = 127
MAX_COILS_PER_READ = 128
INDOOR_WORD_STRIDE, INDOOR_COIL_STRIDE = 25, 64
OUTDOOR_WORD_STRIDE, OUTDOOR_COIL_STRIDE = 10, 48


def group_units(units: list[int], stride: int, used: int, limit: int, max_units: int) -> list[list[int]]:
    """Group consecutive unit numbers so one read spans at most `limit` items."""
    blocks: list[list[int]] = []
    for unit in sorted(set(units)):
        if (
            blocks
            and unit == blocks[-1][-1] + 1
            and len(blocks[-1]) < max_units
            and stride * (unit - blocks[-1][0]) + used <= limit
        ):
            blocks[-1].append(unit)
        else:
            blocks.append([unit])
    return blocks


class GatewayError(Exception):
    """Communication or validation failure."""


class GatewayResponseError(GatewayError):
    """The gateway returned a Modbus exception response."""


class Gateway:
    def __init__(
        self, client: Any, slave: int, write_enabled: bool = False, line: ModbusLine | None = None
    ) -> None:
        if not 1 <= slave <= 247:
            raise ValueError("Modbus address must be 1..247")
        # `line` is shared by every gateway on the same physical bus.
        self.line = line if line is not None else ModbusLine(client)
        self.slave = slave
        self.write_enabled = write_enabled
        self.lock = asyncio.Lock()
        # Largest accepted number of units per request, learned when a block is refused.
        self._block_units: dict[str, int] = {}

    @property
    def client(self) -> Any:
        return self.line.client

    async def _request(
        self, method: str, address: int, *, count: int | None = None, values: list[Any] | None = None
    ) -> Any:
        kwargs: dict[str, Any] = {"device_id": self.slave}
        if count is not None:
            kwargs["count"] = count
        if values is not None:
            kwargs["values"] = values
        loop = asyncio.get_running_loop()
        line = self.line
        async with line.lock:
            try:
                if line.last_end is not None:
                    delay = MIN_GAP - (loop.time() - line.last_end)
                    if delay > 0:
                        await asyncio.sleep(delay)
                client = line.get_client()
                if not client.connected and not await client.connect():
                    raise GatewayError("Could not connect")
                response = await getattr(client, method)(address, **kwargs)
                if response is None:
                    raise GatewayError(f"{method} at {address}: no response")
            except asyncio.CancelledError:
                line.discard()
                raise
            except Exception as err:
                line.discard()
                raise GatewayError(f"{method} at {address}: {err}") from err
            finally:
                line.last_end = loop.time()
        if response.isError():
            raise GatewayResponseError(f"{method} at {address}: {response}")
        return response

    async def scan(self) -> tuple[list[int], list[int]]:
        """Read documented presence coils, not unpopulated unit registers."""
        async with self.lock:
            o = await self._request("read_coils", OUTDOOR_PRESENCE_COIL, count=MAX_OUTDOOR_UNITS)
            i = await self._request("read_coils", INDOOR_PRESENCE_COIL, count=MAX_INDOOR_UNITS)
            if len(o.bits) < MAX_OUTDOOR_UNITS or len(i.bits) < MAX_INDOOR_UNITS:
                raise GatewayError("Incomplete presence response")
            return ([n + 1 for n, b in enumerate(i.bits[:MAX_INDOOR_UNITS]) if b],
                    [n + 1 for n, b in enumerate(o.bits[:MAX_OUTDOOR_UNITS]) if b])

    async def probe(self) -> bool:
        """One minimal read to test whether line, converter and gateway answer.

        A Modbus exception response still proves the gateway is reachable.
        Returns True if something answered, False on any transport failure.
        """
        async with self.lock:
            try:
                await self._request("read_coils", OUTDOOR_PRESENCE_COIL, count=1)
            except GatewayResponseError:
                return True
            except GatewayError:
                return False
            return True

    async def _read_grouped(
        self, key: str, method: str, attribute: str, units: list[int],
        address: Callable[[int], int], stride: int, used: int, limit: int,
    ) -> dict[int, list[Any] | None]:
        """Read the same fields of many units with as few requests as possible.

        Consecutive units sit `stride` words (or coils) apart and only the first
        `used` of each are needed, so neighbouring units are read in one request
        of at most `limit` items. A refused block is retried unit by unit: units
        that do not answer get None, and if every unit answers alone the block
        size is not accepted by the gateway and the limit shrinks for good.
        """
        result: dict[int, list[Any] | None] = {}
        for block in group_units(units, stride, used, limit, self._block_units.get(key, 1 << 30)):
            first = block[0]
            span = stride * (block[-1] - first) + used
            try:
                response = await self._request(method, address(first), count=span)
                data = list(getattr(response, attribute))
                if len(data) < span:
                    raise ValueError("Incomplete block response")
                for unit in block:
                    offset = stride * (unit - first)
                    result[unit] = data[offset:offset + used]
                continue
            except (GatewayResponseError, ValueError) as err:
                if len(block) == 1:
                    _LOGGER.warning("Unit %s: %s", first, err)
                    result[first] = None
                    continue
                _LOGGER.debug("Block %s..%s refused, reading unit by unit: %s", first, block[-1], err)
            answered = 0
            for unit in block:
                try:
                    response = await self._request(method, address(unit), count=used)
                    data = list(getattr(response, attribute))
                    result[unit] = data[:used] if len(data) >= used else None
                except (GatewayResponseError, ValueError) as err:
                    _LOGGER.warning("Unit %s: %s", unit, err)
                    result[unit] = None
                answered += result[unit] is not None
            if answered == len(block):
                self._block_units[key] = len(block) - 1
                _LOGGER.info("Gateway refuses blocks of %s units for %s; using %s", len(block), key, len(block) - 1)
        return result

    async def update(self, indoors: list[int], outdoors: list[int]) -> dict[str, Any]:
        """Return one coherent snapshot; never retain stale values on failure."""
        async with self.lock:
            result: dict[str, Any] = {"indoor": {}, "outdoor": {}, "limits": {}}
            regs = await self._read_grouped(
                "indoor_words", "read_holding_registers", "registers", indoors,
                lambda u: indoor_word(u, 102), INDOOR_WORD_STRIDE, 17, MAX_WORDS_PER_READ,
            )
            coils = await self._read_grouped(
                "indoor_coils", "read_coils", "bits", indoors,
                lambda u: indoor_coil(u, 309), INDOOR_COIL_STRIDE, 11, MAX_COILS_PER_READ,
            )
            for unit in indoors:
                try:
                    words, bits = regs[unit], coils[unit]
                    if words is None or bits is None:
                        raise ValueError("no usable response")
                    status = decode_indoor(words)
                    status.update(communication_error=bits[0], general_error=bits[10])
                    result["indoor"][unit] = status
                    if self.write_enabled:
                        try:
                            shield = await self._request("read_coils", indoor_coil(unit, 305), count=1)
                            if shield.bits and isinstance(shield.bits[0], bool):
                                status["on_shield"] = shield.bits[0]
                        except GatewayResponseError as err:
                            _LOGGER.warning("Indoor unit %s ON shield unavailable: %s", unit, err)
                except (GatewayResponseError, ValueError, IndexError) as err:
                    _LOGGER.warning("Indoor unit %s update failed: %s", unit, err)
                    continue
            out_regs = await self._read_grouped(
                "outdoor_words", "read_holding_registers", "registers", outdoors,
                lambda s: outdoor_word(s, 3303), OUTDOOR_WORD_STRIDE, 6, MAX_WORDS_PER_READ,
            )
            out_coils = await self._read_grouped(
                "outdoor_coils", "read_coils", "bits", outdoors,
                lambda s: outdoor_coil(s, 8488), OUTDOOR_COIL_STRIDE, 12, MAX_COILS_PER_READ,
            )
            for system in outdoors:
                try:
                    r, c = out_regs[system], out_coils[system]
                    if r is None or c is None:
                        raise ValueError("no usable response")
                    t = signed_tenths(r[4])
                    result["outdoor"][system] = {
                        "running_indoor_count": r[0] if 0 <= r[0] <= MAX_INDOOR_UNITS else None,
                        "system_mode": r[3],
                        "ambient_temperature": t if -35 <= t <= 155 else None,
                        "emergency_mode": r[5],
                        "communication_error": c[0],
                        "refrigerant_loss": c[1],
                        "board_communication_error": c[2],
                        "phase_sequence_protection": c[3],
                        "shutdown_failure": c[9],
                        "unit_communication_error": c[10],
                        "compressor_running": c[6],
                        "general_error": c[7],
                        "gateway_communication_error": c[8],
                        "defrosting": c[11],
                    }
                except (GatewayResponseError, ValueError, IndexError) as err:
                    _LOGGER.warning("Outdoor system %s update failed: %s", system, err)
                    continue
                if self.write_enabled:
                    limits = {}
                    for kind, word in (("capacity", 3302), ("demand", 3305)):
                        try:
                            response = await self._request(
                                "read_holding_registers", outdoor_word(system, word), count=1
                            )
                            if len(response.registers) == 1:
                                value = response.registers[0]
                                if 30 <= value <= 100 or (kind == "demand" and value == 0):
                                    limits[kind] = value
                        except GatewayResponseError:
                            continue
                    result["limits"][system] = limits
            if (indoors or outdoors) and not result["indoor"] and not result["outdoor"]:
                raise GatewayError("No discovered units responded successfully")
            return result

    async def turn_off_indoor_units(self, system: int | None = None) -> dict[str, Any]:
        """Send normal individual OFF commands, then read their reported status.

        A successful Modbus write acknowledges the gateway, not the actual unit.
        Unknown associations abort a system-specific operation before any write.
        """
        if not self.write_enabled:
            raise GatewayError("Writes disabled in configuration")
        if system is not None and not 1 <= system <= MAX_OUTDOOR_UNITS:
            raise ValueError("Invalid outdoor system")

        async with self.lock:
            presence = await self._request(
                "read_coils", INDOOR_PRESENCE_COIL, count=MAX_INDOOR_UNITS
            )
            if len(presence.bits) < MAX_INDOOR_UNITS:
                raise GatewayError("Incomplete indoor presence response")
            units = [n + 1 for n, present in
                     enumerate(presence.bits[:MAX_INDOOR_UNITS]) if present]
            if not units:
                raise GatewayError("No indoor units detected; no commands sent")

            if system is not None:
                outside = await self._request(
                    "read_coils", OUTDOOR_PRESENCE_COIL, count=MAX_OUTDOOR_UNITS
                )
                if len(outside.bits) < MAX_OUTDOOR_UNITS or not outside.bits[system - 1]:
                    raise GatewayError("Outdoor system not detected; no commands sent")
                selected = []
                for unit in units:
                    result = await self._request(
                        "read_holding_registers", indoor_word(unit, 118), count=1
                    )
                    if len(result.registers) != 1 or not 1 <= result.registers[0] <= MAX_OUTDOOR_UNITS:
                        raise GatewayError(f"Unknown association for indoor {unit}; no commands sent")
                    if result.registers[0] == system:
                        selected.append(unit)
                units = selected
                if not units:
                    raise GatewayError("No associated indoor units found; no commands sent")

            failures = {}
            for unit in units:
                try:
                    # Word 102+n*25, FC16, value 0x55: normal OFF; not emergency stop.
                    await self._request(
                        "write_registers", indoor_word(unit, 102), values=[0x55]
                    )
                except Exception as err:
                    failures[unit] = f"write failed ({type(err).__name__})"

            # Immediate readback is advisory only: transitions may take longer.
            for unit in units:
                if unit in failures:
                    continue
                try:
                    response = await self._request(
                        "read_holding_registers", indoor_word(unit, 102), count=1
                    )
                    if len(response.registers) != 1 or response.registers[0] != 0x55:
                        failures[unit] = "OFF not confirmed on immediate readback"
                except Exception as err:
                    failures[unit] = f"readback failed ({type(err).__name__})"
            return {"targeted": units, "failures": failures}

    async def write_on_shield(self, unit: int, enabled: bool) -> None:
        """Set the individual ON shield with FC15 and verify coil readback."""
        if not self.write_enabled:
            raise GatewayError("Writes disabled in configuration")
        if not isinstance(enabled, bool) or isinstance(unit, bool) or not isinstance(unit, int):
            raise ValueError("Invalid indoor unit or shield value")
        address = indoor_coil(unit, 305)
        async with self.lock:
            await self._request("write_coils", address, values=[enabled])
            response = await self._request("read_coils", address, count=1)
            if not response.bits or not isinstance(response.bits[0], bool) or response.bits[0] != enabled:
                raise GatewayError("ON shield readback not confirmed")

    async def read_system_limit(self, system: int, kind: str) -> int:
        """Read an optional system limit without affecting the main poll."""
        if kind not in ("capacity", "demand"):
            raise ValueError("Unsupported limit")
        address = outdoor_word(system, 3302 if kind == "capacity" else 3305)
        async with self.lock:
            result = await self._request("read_holding_registers", address, count=1)
            if len(result.registers) != 1:
                raise GatewayError("Incomplete limit response")
            return int(result.registers[0])

    async def write_limit(self, system: int | None, kind: str, value: float) -> None:
        """Write a documented limit; the gateway's response is not physical feedback."""
        if not self.write_enabled:
            raise GatewayError("Writes disabled in configuration")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value not in range(0, 101):
            raise ValueError("Limit must be a whole percentage")
        raw = int(value)
        if kind == "capacity" and system is not None and 30 <= raw <= 100:
            address = outdoor_word(system, 3302)
        elif kind == "demand" and system is not None and (raw == 0 or 30 <= raw <= 100):
            address = outdoor_word(system, 3305)
        elif kind == "gateway_demand" and system is None and (raw == 0 or 30 <= raw <= 100):
            address = 3466
        else:
            raise ValueError("Invalid limit, scope or value")
        async with self.lock:
            await self._request("write_registers", address, values=[raw])

    async def write(self, unit: int, command: str, value: Any) -> None:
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

    def close(self) -> None:
        self.line.discard()
