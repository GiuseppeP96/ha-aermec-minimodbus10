"""Experimental MINIMODBUS10 capacity and demand limits."""
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory, PERCENTAGE
from homeassistant.exceptions import HomeAssistantError
from pymodbus.exceptions import ModbusException

from .entity import gateway_device, outdoor_device
from .gateway import GatewayError


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    if not coordinator.gateway.write_enabled:
        return
    entities = [
        SystemLimit(coordinator, system, kind)
        for system in coordinator.outdoors
        for kind in ("capacity", "demand")
    ]
    entities.append(GatewayDemandLimit(coordinator))
    async_add_entities(entities, update_before_add=True)


class SystemLimit(NumberEntity):
    """Limit read from and written to a single outdoor system."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_step = 1
    _attr_native_max_value = 100
    _attr_mode = NumberMode.BOX
    _attr_should_poll = True

    def __init__(self, coordinator, system, kind):
        self.coordinator = coordinator
        self.system = system
        self.kind = kind
        self._attr_unique_id = f"{coordinator.entry.entry_id}_outdoor_{system}_{kind}_limit"
        self._attr_device_info = outdoor_device(coordinator, system)
        self._attr_name = (
            "Limite capacità sistema (sperimentale)"
            if kind == "capacity"
            else "Limite potenza richiesta sistema (sperimentale)"
        )
        self._attr_native_min_value = 30 if kind == "capacity" else 0
        self._attr_native_value = None

    async def async_update(self):
        try:
            value = await self.coordinator.gateway.read_system_limit(self.system, self.kind)
        except (GatewayError, ModbusException, OSError, TimeoutError, ValueError):
            self._attr_native_value = None
            return
        valid = 30 <= value <= 100 or (self.kind == "demand" and value == 0)
        self._attr_native_value = value if valid else None

    async def async_set_native_value(self, value):
        try:
            await self.coordinator.gateway.write_limit(self.system, self.kind, value)
        except (GatewayError, ModbusException, OSError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(f"Impossibile impostare il limite: {err}") from err
        await self.async_update()
        self.async_write_ha_state()


class GatewayDemandLimit(NumberEntity):
    """Write-only gateway command; no value or physical effect is inferred."""

    _attr_has_entity_name = True
    _attr_name = "Imposta limite potenza gateway (sola scrittura, sperimentale)"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_value = None
    _attr_mode = NumberMode.BOX
    _attr_should_poll = False

    def __init__(self, coordinator):
        self.coordinator = coordinator
        self._attr_unique_id = f"{coordinator.entry.entry_id}_gateway_demand_limit"
        self._attr_device_info = gateway_device(coordinator)

    async def async_set_native_value(self, value):
        try:
            await self.coordinator.gateway.write_limit(None, "gateway_demand", value)
        except (GatewayError, ModbusException, OSError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(f"Impossibile impostare il limite: {err}") from err
