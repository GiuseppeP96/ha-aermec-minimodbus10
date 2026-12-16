"""Climate entities for detected MINIMODBUS10 indoor units."""
from __future__ import annotations

from typing import Any

from homeassistant.components.climate import ClimateEntity, ClimateEntityFeature, HVACMode
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from pymodbus.exceptions import ModbusException

from .coordinator import MiniConfigEntry, MiniCoordinator
from .entity import add_dynamic, indoor_device
from .gateway import GatewayError
from .protocol import FAN_WRITE, MODE_WRITE

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: MiniConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data

    def factory(kind: str, unit: int) -> list[Entity]:
        return [MiniClimate(coordinator, unit)] if kind == "indoor" else []

    add_dynamic(entry, async_add_entities, factory)


class MiniClimate(CoordinatorEntity[MiniCoordinator], ClimateEntity):
    """The state is always derived from the last successful gateway poll."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_min_temp = 16
    _attr_max_temp = 30
    _attr_target_temperature_step = 0.1

    def __init__(self, coordinator: MiniCoordinator, unit: int) -> None:
        super().__init__(coordinator)
        self.unit = unit
        self._attr_unique_id = f"{coordinator.entry.entry_id}_indoor_{unit}_climate"
        self._attr_device_info = indoor_device(coordinator, unit)
        if coordinator.gateway.write_enabled:
            self._attr_supported_features = (
                ClimateEntityFeature.TARGET_TEMPERATURE
                | ClimateEntityFeature.TURN_OFF
                | ClimateEntityFeature.FAN_MODE
            )
            self._attr_hvac_modes = [HVACMode.OFF] + [HVACMode(mode) for mode in MODE_WRITE]
            self._attr_fan_modes = list(FAN_WRITE)
        else:
            self._attr_supported_features = ClimateEntityFeature(0)
            # HA exposes HVAC mode independently of supported_features.
            self._attr_hvac_modes = []

    @property
    def available(self) -> bool:
        return super().available and self.unit in self.coordinator.data["indoor"]

    @property
    def _status(self) -> dict[str, Any]:
        status: dict[str, Any] = self.coordinator.data["indoor"].get(self.unit, {})
        return status

    @property
    def hvac_mode(self) -> HVACMode | None:
        state = self._status
        if state.get("power") is False:
            return HVACMode.OFF
        if state.get("power") is True and state.get("mode"):
            return HVACMode(state["mode"])
        return None

    @property
    def current_temperature(self) -> float | None:
        return self._status.get("current_temperature")

    @property
    def target_temperature(self) -> float | None:
        return self._status.get("target_temperature")

    @property
    def fan_mode(self) -> str | None:
        actual = self._status.get("fan_mode")
        return actual if actual in FAN_WRITE else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "operation_mode_raw": self._status.get("mode_raw"),
            "fan_speed_raw": self._status.get("fan_raw"),
            "fan_speed_actual": self._status.get("fan_mode"),
            "writes_enabled": self.coordinator.gateway.write_enabled,
        }

    async def _write(self, command: str, value: Any) -> None:
        if not self.available:
            raise HomeAssistantError("Indoor unit unavailable; command not sent")
        try:
            await self.coordinator.gateway.write(self.unit, command, value)
        except (GatewayError, ModbusException, ValueError, OSError, TimeoutError) as err:
            raise HomeAssistantError(f"MINIMODBUS10 command failed: {err}") from err

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.OFF:
            await self._write("power", False)
        elif hvac_mode.value in MODE_WRITE:
            # Two independent commands: the first can succeed even if the second fails.
            await self._write("mode", hvac_mode.value)
            await self._write("power", True)
        else:
            raise HomeAssistantError(f"Unsupported mode: {hvac_mode}")
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        await self._write("fan", fan_mode)
        await self.coordinator.async_request_refresh()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        temperature = kwargs.get(ATTR_TEMPERATURE)
        if temperature is None:
            raise HomeAssistantError("Missing target temperature")
        await self._write("temperature", temperature)
        await self.coordinator.async_request_refresh()
