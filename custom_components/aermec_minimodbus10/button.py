"""Experimental, opt-in commands to stop indoor units."""
from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from pymodbus.exceptions import ModbusException

from .entity import gateway_device, outdoor_device
from .gateway import GatewayError

PARALLEL_UPDATES = 1


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    # Restart scan only reads from the bus, so it exists even with writes disabled.
    async_add_entities([RestartScan(coordinator)])
    if not coordinator.gateway.write_enabled:
        return
    async_add_entities(
        [StopIndoorUnits(coordinator, None)]
        + [StopIndoorUnits(coordinator, system) for system in coordinator.outdoors]
    )


class RestartScan(CoordinatorEntity, ButtonEntity):
    """Clear the failure state, re-read unit presence and resume polling."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_name = "Restart scan"
    _attr_icon = "mdi:radar"

    def __init__(self, coordinator):
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_gateway_restart_scan"
        self._attr_device_info = gateway_device(coordinator)

    @property
    def available(self):
        # Must stay usable while polling is suspended and updates are failing.
        return True

    async def async_press(self):
        await self.coordinator.async_restart_scan()


class StopIndoorUnits(CoordinatorEntity, ButtonEntity):
    """Issue normal OFF commands, never emergency-stop commands."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False
    _attr_icon = "mdi:power"

    def __init__(self, coordinator, system):
        super().__init__(coordinator)
        self.system = system
        suffix = f"outdoor_{system}" if system is not None else "gateway"
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{suffix}_stop_indoor"
        self._attr_device_info = (
            outdoor_device(coordinator, system)
            if system is not None
            else gateway_device(coordinator)
        )
        self._attr_name = (
            "Spegni unità interne associate"
            if system is not None
            else "Spegni tutte le unità interne del gateway"
        )

    @property
    def available(self):
        return super().available and (
            self.system is None
            or self.system in self.coordinator.data["outdoor"]
        )

    async def async_press(self):
        if not self.available:
            raise HomeAssistantError("Gateway or outdoor system unavailable; no commands sent")
        try:
            result = await self.coordinator.gateway.turn_off_indoor_units(self.system)
        except (GatewayError, ModbusException, OSError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(f"Shutdown failed: {err}") from err
        finally:
            await self.coordinator.async_request_refresh()

        if result["failures"]:
            details = ", ".join(
                f"{unit}: {reason}" for unit, reason in result["failures"].items()
            )
            raise HomeAssistantError(
                f"Shutdown was partial or not immediately confirmed: {details}"
            )
