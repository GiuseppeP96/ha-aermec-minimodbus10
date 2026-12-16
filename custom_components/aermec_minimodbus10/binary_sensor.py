"""Read-only MINIMODBUS10 diagnostic status."""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import MiniConfigEntry, MiniCoordinator
from .entity import gateway_device, indoor_device, outdoor_device

PARALLEL_UPDATES = 0

# key in the coordinator data -> (translation_key, is_problem)
INDOOR: dict[str, tuple[str, bool]] = {
    "communication_error": ("indoor_gateway_communication_fault", True),
    "general_error": ("indoor_general_fault", True),
}
OUTDOOR: dict[str, tuple[str, bool]] = {
    "communication_error": ("outdoor_communication_fault", True),
    "refrigerant_loss": ("outdoor_refrigerant_loss", True),
    "board_communication_error": ("outdoor_board_communication_fault", True),
    "phase_sequence_protection": ("outdoor_phase_sequence_protection", True),
    "shutdown_failure": ("outdoor_shutdown_fault", True),
    "unit_communication_error": ("outdoor_unit_communication_fault", True),
    "general_error": ("outdoor_general_fault", True),
    "gateway_communication_error": ("outdoor_gateway_communication_fault", True),
    "compressor_running": ("outdoor_compressor_running", False),
    "defrosting": ("outdoor_defrosting", False),
}


async def async_setup_entry(
    hass: HomeAssistant, entry: MiniConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([PollingSuspended(coordinator)])
    async_add_entities([
        MiniBinarySensor(coordinator, kind, unit, key, description)
        for kind, units, definitions in (
            ("indoor", coordinator.indoors, INDOOR),
            ("outdoor", coordinator.outdoors, OUTDOOR),
        )
        for unit in units
        for key, description in definitions.items()
    ])


class PollingSuspended(CoordinatorEntity[MiniCoordinator], BinarySensorEntity):
    """On when too many consecutive failures stopped the polling."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "polling_suspended"

    def __init__(self, coordinator: MiniCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_gateway_polling_suspended"
        self._attr_device_info = gateway_device(coordinator)

    @property
    def available(self) -> bool:
        # Must stay visible while polling is suspended and updates are failing.
        return True

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.breaker.tripped)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        breaker = self.coordinator.breaker
        return {"consecutive_failures": breaker.failures, "failure_limit": breaker.limit}


class MiniBinarySensor(CoordinatorEntity[MiniCoordinator], BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self, coordinator: MiniCoordinator, kind: str, unit: int, key: str, description: tuple[str, bool]
    ) -> None:
        super().__init__(coordinator)
        self.kind, self.unit, self.key = kind, unit, key
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{kind}_{unit}_{key}"
        self._attr_device_info = (
            indoor_device(coordinator, unit) if kind == "indoor"
            else outdoor_device(coordinator, unit)
        )
        self._attr_translation_key, is_problem = description
        if is_problem:
            self._attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def available(self) -> bool:
        return super().available and self.unit in self.coordinator.data[self.kind]

    @property
    def is_on(self) -> bool | None:
        value: bool | None = self.coordinator.data[self.kind].get(self.unit, {}).get(self.key)
        return value
