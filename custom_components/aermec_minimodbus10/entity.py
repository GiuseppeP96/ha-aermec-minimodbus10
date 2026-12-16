"""Device registry helpers."""
from __future__ import annotations

from collections.abc import Callable

from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN
from .coordinator import MiniConfigEntry, MiniCoordinator


def find_device(registry: dr.DeviceRegistry, identifier: tuple[str, str], entry_id: str) -> dr.DeviceEntry | None:
    """Look up a device by identifier, using the non-deprecated API when available."""
    by_identifier = getattr(registry, "async_get_device_by_identifier", None)
    if by_identifier is not None:
        found: dr.DeviceEntry | None = by_identifier(identifier, entry_id)
        return found
    return registry.async_get_device(identifiers={identifier})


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


def add_dynamic(
    entry: MiniConfigEntry,
    async_add_entities: AddEntitiesCallback,
    factory: Callable[[str, int], list[Entity]],
) -> None:
    """Create entities for every unit known now and for units discovered later.

    `factory(kind, unit)` returns the entities of one indoor/outdoor unit.
    New units found by a rescan are added without reloading the integration.
    """
    coordinator = entry.runtime_data
    added: set[tuple[str, int]] = set()

    def discover() -> None:
        new: list[Entity] = []
        register_parent_devices(coordinator.hass, entry, coordinator)
        for kind, units in (("indoor", coordinator.indoors), ("outdoor", coordinator.outdoors)):
            for unit in sorted(units):
                if (kind, unit) in added:
                    continue
                added.add((kind, unit))
                new.extend(factory(kind, unit))
        if new:
            async_add_entities(new)

    discover()
    entry.async_on_unload(coordinator.async_add_listener(discover))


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
        parent = find_device(
            dr.async_get(coordinator.hass),
            outdoor_identifier(coordinator, system),
            coordinator.entry.entry_id,
        )
        if parent is not None:
            info["via_device_id"] = parent.id
    return info
