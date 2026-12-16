"""Experimental individual ON shielding for MINIMODBUS10."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from pymodbus.exceptions import ModbusException

from .coordinator import MiniConfigEntry, MiniCoordinator
from .entity import add_dynamic, indoor_device
from .gateway import GatewayError

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: MiniConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    if not coordinator.gateway.write_enabled:
        return

    def factory(kind: str, unit: int) -> list[Entity]:
        return [OnShieldSwitch(coordinator, unit)] if kind == "indoor" else []

    add_dynamic(entry, async_add_entities, factory)


class OnShieldSwitch(CoordinatorEntity[MiniCoordinator], SwitchEntity):
    """ON means shielding is active, not that the indoor unit is running."""

    _attr_has_entity_name = True
    _attr_translation_key = "local_power_on_lock"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: MiniCoordinator, unit: int) -> None:
        super().__init__(coordinator)
        self.unit = unit
        self._pending_read = False
        self._writing = False
        self._attr_unique_id = f"{coordinator.entry.entry_id}_indoor_{unit}_on_shield"
        self._attr_device_info = indoor_device(coordinator, unit)

    @property
    def available(self) -> bool:
        return (
            super().available
            and not self._pending_read
            and self.is_on is not None
        )

    @property
    def is_on(self) -> bool | None:
        value: bool | None = self.coordinator.data.get("indoor", {}).get(self.unit, {}).get("on_shield")
        return value

    def _handle_coordinator_update(self) -> None:
        if not self._writing and self.coordinator.last_update_success and self.is_on is not None:
            self._pending_read = False
        super()._handle_coordinator_update()

    async def _set_shield(self, enabled: bool) -> None:
        if not self.available:
            raise HomeAssistantError("Lock state unavailable; command not sent")
        self._pending_read = True
        self._writing = True
        self.async_write_ha_state()
        try:
            await self.coordinator.gateway.write_on_shield(self.unit, enabled)
        except (GatewayError, ModbusException, OSError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(
                f"Power-on lock not confirmed; the outcome may be uncertain: {err}"
            ) from err
        finally:
            self._writing = False
            await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set_shield(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set_shield(False)
