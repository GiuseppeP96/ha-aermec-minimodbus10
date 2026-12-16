"""Read-only measurements and diagnostic values."""
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .entity import indoor_device, outdoor_device

INDOOR = {
    "outlet_temperature": ("Air outlet temperature", SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS),
    "fan_mode": ("Actual fan speed", None, None),
    "mode_raw": ("Operation mode code", None, None),
}
OUTDOOR = {
    "ambient_temperature": ("Outdoor temperature", SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS),
    "running_indoor_count": ("Running indoor units", None, None),
    "system_mode": ("System mode code", None, None),
    "emergency_mode": ("Emergency operation code", None, None),
}

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities):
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


class MiniSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, kind, unit, key, description):
        super().__init__(coordinator)
        self.kind, self.unit, self.key = kind, unit, key
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{kind}_{unit}_{key}"
        self._attr_device_info = (
            indoor_device(coordinator, unit) if kind == "indoor"
            else outdoor_device(coordinator, unit)
        )
        self._attr_name, self._attr_device_class, self._attr_native_unit_of_measurement = description
        if self._attr_device_class == SensorDeviceClass.TEMPERATURE:
            self._attr_state_class = SensorStateClass.MEASUREMENT
        else:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self):
        return super().available and self.unit in self.coordinator.data[self.kind]

    @property
    def native_value(self):
        return self.coordinator.data[self.kind].get(self.unit, {}).get(self.key)
