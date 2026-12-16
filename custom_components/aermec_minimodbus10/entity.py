"""Device registry helpers."""
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from .const import DOMAIN


def gateway_device(coordinator):
    return DeviceInfo(
        identifiers={(DOMAIN, f"{coordinator.entry.entry_id}_gateway")},
        manufacturer="Aermec",
        model="MINIMODBUS10",
        name=f"{coordinator.entry.title} Gateway",
    )


def outdoor_identifier(coordinator, system):
    return (DOMAIN, f"{coordinator.entry.entry_id}_outdoor_{system}")


def outdoor_device(coordinator, system):
    return DeviceInfo(
        identifiers={outdoor_identifier(coordinator, system)},
        manufacturer="Aermec",
        model="MINIMODBUS10 outdoor system",
        name=f"{coordinator.entry.title} Outdoor {system}",
    )


def register_parent_devices(hass, entry, coordinator):
    """Register gateway and outdoor devices first, so children can reference their ids."""
    registry = dr.async_get(hass)
    registry.async_get_or_create(config_entry_id=entry.entry_id, **gateway_device(coordinator))
    for system in coordinator.outdoors:
        registry.async_get_or_create(config_entry_id=entry.entry_id, **outdoor_device(coordinator, system))


def indoor_device(coordinator, unit):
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
