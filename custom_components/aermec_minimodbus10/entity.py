"""Device registry helpers."""
from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN
from .coordinator import MiniConfigEntry, MiniCoordinator


def gateway_device(coordinator: MiniCoordinator) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, f"{coordinator.entry.entry_id}_gateway")},
        manufacturer="Aermec",
        model="MINIMODBUS10",
        name=f"{coordinator.entry.title} Gateway",
    )


def outdoor_identifier(coordinator: MiniCoordinator, system: int) -> tuple[str, str]:
    return (DOMAIN, f"{coordinator.entry.entry_id}_outdoor_{system}")


def outdoor_device(coordinator: MiniCoordinator, system: int) -> DeviceInfo:
    return DeviceInfo(
        identifiers={outdoor_identifier(coordinator, system)},
        manufacturer="Aermec",
        model="MINIMODBUS10 outdoor system",
        name=f"{coordinator.entry.title} Outdoor {system}",
    )


def register_parent_devices(
    hass: HomeAssistant, entry: MiniConfigEntry, coordinator: MiniCoordinator
) -> None:
    """Register gateway and outdoor devices first, so children can reference their ids."""
    registry = dr.async_get(hass)
    registry.async_get_or_create(config_entry_id=entry.entry_id, **gateway_device(coordinator))
    for system in coordinator.outdoors:
        registry.async_get_or_create(
            config_entry_id=entry.entry_id, **outdoor_device(coordinator, system)
        )


def indoor_device(coordinator: MiniCoordinator, unit: int) -> DeviceInfo:
    state = coordinator.data["indoor"].get(unit, {})
    system = state.get("outdoor_unit")
    info = DeviceInfo(
        identifiers={(DOMAIN, f"{coordinator.entry.entry_id}_indoor_{unit}")},
        manufacturer="Aermec",
        model="MINIMODBUS10 indoor unit",
        name=f"{coordinator.entry.title} Indoor {unit}",
    )
    if system in coordinator.outdoors:
        parent = dr.async_get(coordinator.hass).async_get_device(
            identifiers={outdoor_identifier(coordinator, system)}
        )
        if parent is not None:
            info["via_device_id"] = parent.id
    return info
