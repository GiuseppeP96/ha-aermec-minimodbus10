"""Read-only MINIMODBUS10 diagnostic status."""
from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .entity import gateway_device, indoor_device, outdoor_device

INDOOR = {
    "communication_error": ("Gateway communication fault", True),
    "general_error": ("General fault", True),
}
OUTDOOR = {
    "communication_error": ("Communication fault", True),
    "refrigerant_loss": ("Refrigerant loss protection", True),
    "board_communication_error": ("Main board to drive board communication fault", True),
    "phase_sequence_protection": ("Power phase sequence protection", True),
    "shutdown_failure": ("System shutdown fault", True),
    "unit_communication_error": ("Unit communication fault", True),
    "general_error": ("General fault", True),
    "gateway_communication_error": ("Gateway communication fault", True),
    "compressor_running": ("Compressor running", False),
    "defrosting": ("Defrosting", False),
}

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities):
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


class PollingSuspended(CoordinatorEntity, BinarySensorEntity):
    """On when too many consecutive failures stopped the polling."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_name = "Polling suspended"

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_gateway_polling_suspended"
        self._attr_device_info = gateway_device(coordinator)

    @property
    def available(self):
        # Must stay visible while polling is suspended and updates are failing.
        return True

    @property
    def is_on(self):
        return self.coordinator.breaker.tripped

    @property
    def extra_state_attributes(self):
        breaker = self.coordinator.breaker
        return {"consecutive_failures": breaker.failures, "failure_limit": breaker.limit}


class MiniBinarySensor(CoordinatorEntity, BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, kind, unit, key, description):
        super().__init__(coordinator)
        self.kind, self.unit, self.key = kind, unit, key
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{kind}_{unit}_{key}"
        self._attr_device_info = (
            indoor_device(coordinator, unit) if kind == "indoor"
            else outdoor_device(coordinator, unit)
        )
        self._attr_name, is_problem = description
        if is_problem:
            self._attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def available(self):
        return super().available and self.unit in self.coordinator.data[self.kind]

    @property
    def is_on(self):
        return self.coordinator.data[self.kind].get(self.unit, {}).get(self.key)
