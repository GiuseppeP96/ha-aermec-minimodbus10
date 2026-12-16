"""Aermec MINIMODBUS10 Home Assistant integration."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import logging

from pymodbus.client import AsyncModbusSerialClient, AsyncModbusTcpClient
from pymodbus.exceptions import ModbusException
from pymodbus.framer import FramerType

from homeassistant.config_entries import ConfigEntry, ConfigEntryNotReady
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .entity import register_parent_devices
from .gateway import Gateway, GatewayError
from .protocol import FailureBreaker, probe_delay, should_rescan

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.CLIMATE, Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON, Platform.NUMBER, Platform.SWITCH]


class MiniCoordinator(DataUpdateCoordinator):
    """Poll the detected units without optimistic state updates."""

    def __init__(self, hass, entry, gateway, indoors, outdoors):
        super().__init__(
            hass, _LOGGER, name=entry.title, config_entry=entry,
            update_interval=timedelta(seconds=entry.data["interval"]),
        )
        self.entry = entry
        self.gateway = gateway
        self.indoors = indoors
        self.outdoors = outdoors
        self.breaker = FailureBreaker()
        self._cycle = 0
        self._force_rescan = False
        self._probe_attempt = 0
        self._cancel_probe = None

    def _schedule_probe(self):
        self._cancel_probe_timer()
        delay = probe_delay(self._probe_attempt)
        _LOGGER.info("MINIMODBUS10: next automatic recovery probe in %s s", delay)
        self._cancel_probe = async_call_later(self.hass, delay, self._async_probe)

    def _cancel_probe_timer(self):
        if self._cancel_probe is not None:
            self._cancel_probe()
            self._cancel_probe = None

    async def _async_probe(self, _now):
        """Single minimal read while suspended; resume only if the gateway answers."""
        self._cancel_probe_timer()
        if not self.breaker.tripped:
            return
        if await self.gateway.probe():
            _LOGGER.info("MINIMODBUS10: gateway answers again, resuming polling")
            await self.async_restart_scan()
        else:
            self._probe_attempt += 1
        if self.breaker.tripped:
            self._schedule_probe()

    async def async_shutdown(self):
        self._cancel_probe_timer()
        await super().async_shutdown()

    async def _async_update_data(self):
        if self.breaker.tripped:
            raise UpdateFailed("Polling suspended after too many failures: use 'Restart scan'")
        try:
            async with asyncio.timeout(120):
                if self._force_rescan or should_rescan(self._cycle):
                    self._force_rescan = False
                    indoors, outdoors = await self.gateway.scan()
                    if set(indoors) - set(self.indoors) or set(outdoors) - set(self.outdoors):
                        # Entities are created once at setup: reload to add the new units.
                        # Units that disappeared are kept and simply become unavailable.
                        _LOGGER.info("New units detected, reloading the integration")
                        self.hass.config_entries.async_schedule_reload(self.entry.entry_id)
                self._cycle += 1
                data = await self.gateway.update(self.indoors, self.outdoors)
                self.breaker.record_success()
                self._probe_attempt = 0
                return data
        except (GatewayError, ModbusException, OSError, TimeoutError, ValueError) as err:
            if self.breaker.record_failure():
                # Stop polling entirely so a dead bus is not hammered until the user restarts.
                self.update_interval = None
                _LOGGER.error(
                    "MINIMODBUS10: %s consecutive failed cycles, polling suspended. "
                    "Press 'Restart scan' to resume. Last error: %s",
                    self.breaker.limit, err,
                )
                self._schedule_probe()
                # The coordinator only notifies on the first failure: push the
                # "polling suspended" state to the entities explicitly.
                self.async_update_listeners()
            raise UpdateFailed(f"MINIMODBUS10 communication error: {err}") from err

    async def async_restart_scan(self):
        """Clear the failure state, re-read unit presence and resume polling."""
        self._cancel_probe_timer()
        self.breaker.reset()
        self._cycle = 0
        self._force_rescan = True
        self.update_interval = timedelta(seconds=self.entry.data["interval"])
        await self.async_refresh()


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    data = entry.data

    def client_factory():
        if data["transport"] == "serial":
            return AsyncModbusSerialClient(
                port=data["serial_port"], baudrate=data["baudrate"],
                bytesize=8, parity="N", stopbits=1, timeout=3, retries=0,
            )
        kwargs = {"host": data["host"], "port": data["port"], "timeout": 3, "retries": 0}
        if data["transport"] == "rtu_tcp":
            kwargs["framer"] = FramerType.RTU
        return AsyncModbusTcpClient(**kwargs)

    gateway = Gateway(client_factory, data["slave"], data["write_enabled"])
    try:
        async with asyncio.timeout(30):
            indoors, outdoors = await gateway.scan()
        if not indoors and not outdoors:
            raise GatewayError("No indoor units or outdoor systems detected")
        coordinator = MiniCoordinator(hass, entry, gateway, indoors, outdoors)
        await coordinator.async_config_entry_first_refresh()
    except (GatewayError, ModbusException, OSError, TimeoutError, ValueError) as err:
        gateway.close()
        raise ConfigEntryNotReady(f"MINIMODBUS10 unavailable: {err}") from err
    except Exception:
        gateway.close()
        raise

    entry.runtime_data = coordinator
    try:
        # Parents first: child devices reference them through via_device_id.
        register_parent_devices(hass, entry, coordinator)
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        gateway.close()
        raise
    entry.async_on_unload(gateway.close)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
