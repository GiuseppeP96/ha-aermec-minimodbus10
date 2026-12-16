"""Read-only measurements and diagnostic values."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import MiniConfigEntry, MiniCoordinator
from .entity import indoor_device, outdoor_device

# key in the coordinator data -> (translation_key, device_class, unit)
INDOOR: dict[str, tuple[str, SensorDeviceClass | None, str | None]] = {
    "outlet_temperature": ("indoor_outlet_temperature", SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS),
    "fan_mode": ("indoor_fan_speed", None, None),
    "mode_raw": ("indoor_mode_code", None, None),
}
OUTDOOR: dict[str, tuple[str, SensorDeviceClass | None, str | None]] = {
    "ambient_temperature": ("outdoor_temperature", SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS),
    "running_indoor_count": ("outdoor_running_indoor_units", None, None),
    "system_mode": ("outdoor_system_mode_code", None, None),
    "emergency_mode": ("outdoor_emergency_code", None, None),
}

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: MiniConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([
        MiniSensor(coordinator, kind, unit, key, description)
        for kind, units, definitions in (
            ("indoor", coordinator.indoors, INDOOR),
            ("outdoor", coordinator.outdoors, OUTDOOR),
        )
        for unit in units
        for key, description in definitions.items()
    ])


class MiniSensor(CoordinatorEntity[MiniCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MiniCoordinator,
        kind: str,
        unit: int,
        key: str,
        description: tuple[str, SensorDeviceClass | None, str | None],
    ) -> None:
        super().__init__(coordinator)
        self.kind, self.unit, self.key = kind, unit, key
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{kind}_{unit}_{key}"
        self._attr_device_info = (
            indoor_device(coordinator, unit) if kind == "indoor"
            else outdoor_device(coordinator, unit)
        )
        self._attr_translation_key, self._attr_device_class, self._attr_native_unit_of_measurement = description
        if self._attr_device_class == SensorDeviceClass.TEMPERATURE:
            self._attr_state_class = SensorStateClass.MEASUREMENT
        else:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self) -> bool:
        return super().available and self.unit in self.coordinator.data[self.kind]

    @property
    def native_value(self) -> Any:
        return self.coordinator.data[self.kind].get(self.unit, {}).get(self.key)
