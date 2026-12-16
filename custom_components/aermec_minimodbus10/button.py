"""Restart-scan button and experimental, opt-in commands to stop indoor units."""
from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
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
    # Restart scan only reads from the bus, so it exists even with writes disabled.
    async_add_entities([RestartScan(coordinator)])
    if not coordinator.gateway.write_enabled:
        return
    async_add_entities([StopIndoorUnits(coordinator, None)])

    def factory(kind: str, unit: int) -> list[Entity]:
        return [StopIndoorUnits(coordinator, unit)] if kind == "outdoor" else []

    add_dynamic(entry, async_add_entities, factory)


class RestartScan(CoordinatorEntity[MiniCoordinator], ButtonEntity):
    """Clear the failure state, re-read unit presence and resume polling."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "restart_scan"

    def __init__(self, coordinator: MiniCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_gateway_restart_scan"
        self._attr_device_info = gateway_device(coordinator)

    @property
    def available(self) -> bool:
        # Must stay usable while polling is suspended and updates are failing.
        return True

    async def async_press(self) -> None:
        await self.coordinator.async_restart_scan()


class StopIndoorUnits(CoordinatorEntity[MiniCoordinator], ButtonEntity):
    """Issue normal OFF commands, never emergency-stop commands."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: MiniCoordinator, system: int | None) -> None:
        super().__init__(coordinator)
        self.system = system
        suffix = f"outdoor_{system}" if system is not None else "gateway"
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{suffix}_stop_indoor"
        self._attr_device_info = (
            outdoor_device(coordinator, system)
            if system is not None
            else gateway_device(coordinator)
        )
        self._attr_translation_key = (
            "stop_associated_indoor_units" if system is not None else "stop_all_indoor_units"
        )

    @property
    def available(self) -> bool:
        return super().available and (
            self.system is None
            or self.system in self.coordinator.data["outdoor"]
        )

    async def async_press(self) -> None:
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
