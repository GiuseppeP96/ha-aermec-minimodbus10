"""Experimental individual ON shielding for MINIMODBUS10."""
from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from pymodbus.exceptions import ModbusException

from .entity import indoor_device
from .gateway import GatewayError

PARALLEL_UPDATES = 1


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    if not coordinator.gateway.write_enabled:
        return
    async_add_entities([OnShieldSwitch(coordinator, unit) for unit in coordinator.indoors])


class OnShieldSwitch(CoordinatorEntity, SwitchEntity):
    """ON means shielding is active, not that the indoor unit is running."""

    _attr_has_entity_name = True
    _attr_name = "Blocco accensione locale (sperimentale)"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator, unit):
        super().__init__(coordinator)
        self.unit = unit
        self._pending_read = False
        self._writing = False
        self._attr_unique_id = f"{coordinator.entry.entry_id}_indoor_{unit}_on_shield"
        self._attr_device_info = indoor_device(coordinator, unit)

    @property
    def available(self):
        return (
            super().available
            and not self._pending_read
            and self.is_on is not None
        )

    @property
    def is_on(self):
        return self.coordinator.data.get("indoor", {}).get(self.unit, {}).get("on_shield")

    def _handle_coordinator_update(self):
        if not self._writing and self.coordinator.last_update_success and self.is_on is not None:
            self._pending_read = False
        super()._handle_coordinator_update()

    async def _set_shield(self, enabled):
        if not self.available:
            raise HomeAssistantError("Stato del blocco non disponibile; comando non inviato")
        self._pending_read = True
        self._writing = True
        self.async_write_ha_state()
        try:
            await self.coordinator.gateway.write_on_shield(self.unit, enabled)
        except (GatewayError, ModbusException, OSError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(
                f"Blocco accensione non confermato; esito potenzialmente incerto: {err}"
            ) from err
        finally:
            self._writing = False
            await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs):
        await self._set_shield(True)

    async def async_turn_off(self, **kwargs):
        await self._set_shield(False)
