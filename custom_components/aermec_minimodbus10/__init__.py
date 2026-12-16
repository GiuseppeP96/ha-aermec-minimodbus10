"""Aermec MINIMODBUS10 Home Assistant integration."""
from __future__ import annotations

import asyncio

from pymodbus.exceptions import ModbusException

from homeassistant.config_entries import ConfigEntryNotReady
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .client import make_client
from .coordinator import MiniConfigEntry, MiniCoordinator
from .entity import register_parent_devices
from .gateway import Gateway, GatewayError

PLATFORMS = [
    Platform.CLIMATE, Platform.SENSOR, Platform.BINARY_SENSOR,
    Platform.BUTTON, Platform.NUMBER, Platform.SWITCH,
]


async def async_setup_entry(hass: HomeAssistant, entry: MiniConfigEntry) -> bool:
    data = entry.data
    gateway = Gateway(lambda: make_client(data), data["slave"], data["write_enabled"])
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
        # Parents first: child devices reference them through via_device_id.
        register_parent_devices(hass, entry, coordinator)
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        gateway.close()
        raise
    entry.async_on_unload(gateway.close)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MiniConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
