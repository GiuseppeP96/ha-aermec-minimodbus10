"""Device registry helpers."""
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
        info["via_device"] = outdoor_identifier(coordinator, system)
    return info
