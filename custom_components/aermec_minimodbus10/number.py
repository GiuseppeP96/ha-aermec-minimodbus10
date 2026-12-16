"""Experimental MINIMODBUS10 capacity and demand limits."""
from __future__ import annotations

from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from pymodbus.exceptions import ModbusException

from .coordinator import MiniConfigEntry, MiniCoordinator
from .entity import add_dynamic, gateway_device, outdoor_device
from .gateway import GatewayError

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: MiniConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    if not coordinator.gateway.write_enabled:
        return
    async_add_entities([GatewayDemandLimit(coordinator)])

    def factory(kind: str, unit: int) -> list[Entity]:
        if kind != "outdoor":
            return []
        return [SystemLimit(coordinator, unit, limit) for limit in ("capacity", "demand")]

    add_dynamic(entry, async_add_entities, factory)


class SystemLimit(CoordinatorEntity[MiniCoordinator], NumberEntity):
    """A system limit read from the gateway, not an actual power measurement."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_step = 1
    _attr_native_max_value = 100
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: MiniCoordinator, system: int, kind: str) -> None:
        super().__init__(coordinator)
        self.system = system
        self.kind = kind
        self._attr_unique_id = f"{coordinator.entry.entry_id}_outdoor_{system}_{kind}_limit"
        self._attr_device_info = outdoor_device(coordinator, system)
        self._attr_translation_key = (
            "system_capacity_limit" if kind == "capacity" else "system_demand_limit"
        )
        self._attr_native_min_value = 30 if kind == "capacity" else 0

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.system in self.coordinator.data["outdoor"]
            and self.kind in self.coordinator.data.get("limits", {}).get(self.system, {})
        )

    @property
    def native_value(self) -> float | None:
        value: float | None = self.coordinator.data.get("limits", {}).get(self.system, {}).get(self.kind)
        return value

    async def async_set_native_value(self, value: float) -> None:
        if not self.available:
            raise HomeAssistantError("System limit unavailable; command not sent")
        try:
            await self.coordinator.gateway.write_limit(self.system, self.kind, value)
        except (GatewayError, ModbusException, OSError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(f"Unable to set the limit: {err}") from err
        await self.coordinator.async_request_refresh()


class GatewayDemandLimit(CoordinatorEntity[MiniCoordinator], NumberEntity):
    """Write-only command: the displayed value is the last acknowledged command."""

    _attr_has_entity_name = True
    _attr_translation_key = "gateway_demand_limit_command"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_value = None
    _attr_mode = NumberMode.BOX
    _attr_extra_state_attributes = {"value_is": "last_acknowledged_command_not_readback"}

    def __init__(self, coordinator: MiniCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_gateway_demand_limit"
        self._attr_device_info = gateway_device(coordinator)

    async def async_set_native_value(self, value: float) -> None:
        if not self.available:
            raise HomeAssistantError("Gateway unavailable; command not sent")
        try:
            await self.coordinator.gateway.write_limit(None, "gateway_demand", value)
        except (GatewayError, ModbusException, OSError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(f"Unable to set the limit: {err}") from err
        self._attr_native_value = value
        self.async_write_ha_state()
