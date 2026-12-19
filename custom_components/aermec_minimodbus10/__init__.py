"""Aermec MINIMODBUS10 Home Assistant integration."""
from __future__ import annotations

import asyncio

from pymodbus.exceptions import ModbusException

from homeassistant.config_entries import ConfigEntry, ConfigEntryNotReady
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry

from .client import make_client
from .cloud_mqtt import EntityMirror, async_withdraw, settings_from_options
from .const import DOMAIN
from .coordinator import MiniConfigEntry, MiniCoordinator
from .entity import register_parent_devices
from .gateway import Gateway, GatewayError
from .modbus_line import acquire_line, release_line

PLATFORMS = [
    Platform.CLIMATE, Platform.SENSOR, Platform.BINARY_SENSOR,
    Platform.BUTTON, Platform.NUMBER, Platform.SWITCH,
]


async def async_setup_entry(hass: HomeAssistant, entry: MiniConfigEntry) -> bool:
    data = dict(entry.data)
    line = acquire_line(hass, DOMAIN, data, lambda: make_client(data))
    gateway = Gateway(None, data["slave"], data["write_enabled"], line)
    try:
        async with asyncio.timeout(30):
            indoors, outdoors = await gateway.scan()
        if not indoors and not outdoors:
            raise GatewayError("No indoor units or outdoor systems detected")
        coordinator = MiniCoordinator(hass, entry, gateway, indoors, outdoors)
        await coordinator.async_config_entry_first_refresh()
    except (GatewayError, ModbusException, OSError, TimeoutError, ValueError) as err:
        release_line(hass, DOMAIN, data)
        raise ConfigEntryNotReady(f"MINIMODBUS10 unavailable: {err}") from err
    except Exception:
        release_line(hass, DOMAIN, data)
        raise

    entry.runtime_data = coordinator
    try:
        # Parents first: child devices reference them through via_device_id.
        register_parent_devices(hass, entry, coordinator)
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        release_line(hass, DOMAIN, data)
        raise
    entry.async_on_unload(lambda: release_line(hass, DOMAIN, data))
    if (mqtt_settings := settings_from_options(entry.options)) is not None:
        mirror = EntityMirror(hass, entry, DOMAIN, mqtt_settings)
        await mirror.async_start()
        entry.async_on_unload(mirror.async_stop)
    return True


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: MiniConfigEntry, device_entry: DeviceEntry
) -> bool:
    """Allow deleting a device only if its unit is no longer detected on the bus."""
    coordinator = entry.runtime_data
    prefix = entry.entry_id
    live = {f"{prefix}_gateway"}
    live |= {f"{prefix}_indoor_{unit}" for unit in coordinator.indoors}
    live |= {f"{prefix}_outdoor_{system}" for system in coordinator.outdoors}
    return not any(
        domain == DOMAIN and identifier in live
        for domain, identifier in device_entry.identifiers
    )


async def async_unload_entry(hass: HomeAssistant, entry: MiniConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete the mirrored entities from the remote Home Assistant."""
    if (settings := settings_from_options(entry.options)) is not None:
        await async_withdraw(hass, entry.entry_id, DOMAIN, settings)
