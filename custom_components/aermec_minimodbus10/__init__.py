"""Aermec MINIMODBUS10 Home Assistant integration."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import logging

from pymodbus.client import AsyncModbusSerialClient, AsyncModbusTcpClient
from pymodbus.exceptions import ModbusException
from pymodbus.framer import FramerType

from homeassistant.config_entries import ConfigEntry, ConfigEntryNotReady
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .gateway import Gateway, GatewayError

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.CLIMATE, Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON, Platform.NUMBER, Platform.SWITCH]


class MiniCoordinator(DataUpdateCoordinator):
    """Poll the detected units without optimistic state updates."""

    def __init__(self, hass, entry, gateway, indoors, outdoors):
        super().__init__(
            hass, _LOGGER, name=entry.title,
            update_interval=timedelta(seconds=entry.data["interval"]),
        )
        self.entry = entry
        self.gateway = gateway
        self.indoors = indoors
        self.outdoors = outdoors

    async def _async_update_data(self):
        try:
            async with asyncio.timeout(120):
                return await self.gateway.update(self.indoors, self.outdoors)
        except (GatewayError, ModbusException, OSError, TimeoutError, ValueError) as err:
            raise UpdateFailed(f"MINIMODBUS10 communication error: {err}") from err


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    data = entry.data

    def client_factory():
        if data["transport"] == "serial":
            return AsyncModbusSerialClient(
                port=data["serial_port"], baudrate=data["baudrate"],
                bytesize=8, parity="N", stopbits=1, timeout=3, retries=0,
            )
        kwargs = {"host": data["host"], "port": data["port"], "timeout": 3, "retries": 0}
        if data["transport"] == "rtu_tcp":
            kwargs["framer"] = FramerType.RTU
        return AsyncModbusTcpClient(**kwargs)

    gateway = Gateway(client_factory, data["slave"], data["write_enabled"])
    try:
        async with asyncio.timeout(30):
            indoors, outdoors = await gateway.scan()
        if not indoors and not outdoors:
            raise GatewayError("No indoor units or outdoor systems detected")
        coordinator = MiniCoordinator(hass, entry, gateway, indoors, outdoors)
        await coordinator.async_config_entry_first_refresh()
    except (GatewayError, ModbusException, OSError, TimeoutError, ValueError) as err:
        gateway.close()
        raise ConfigEntryNotReady(f"MINIMODBUS10 unavailable: {err}") from err
    except Exception:
        gateway.close()
        raise

    entry.runtime_data = coordinator
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        gateway.close()
        raise
    entry.async_on_unload(gateway.close)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
