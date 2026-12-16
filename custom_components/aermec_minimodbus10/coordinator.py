"""Coordinator: polling, failure breaker, automatic recovery probe, repair issue."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from typing import Any

from pymodbus.exceptions import ModbusException

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    DEFAULT_FAILURE_LIMIT,
    DEFAULT_RESCAN_EVERY,
    DOMAIN,
    ISSUE_POLLING_SUSPENDED,
    OPT_FAILURE_LIMIT,
    OPT_RESCAN_EVERY,
)
from .gateway import Gateway, GatewayError
from .protocol import FailureBreaker, probe_delay, should_rescan

_LOGGER = logging.getLogger(__name__)

type MiniConfigEntry = ConfigEntry[MiniCoordinator]


class MiniCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll the detected units without optimistic state updates."""

    config_entry: MiniConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: MiniConfigEntry,
        gateway: Gateway,
        indoors: list[int],
        outdoors: list[int],
    ) -> None:
        super().__init__(
            hass, _LOGGER, name=entry.title, config_entry=entry,
            update_interval=timedelta(seconds=entry.data["interval"]),
        )
        self.entry = entry
        self.gateway = gateway
        self.indoors = indoors
        self.outdoors = outdoors
        self.rescan_every: int = int(entry.options.get(OPT_RESCAN_EVERY, DEFAULT_RESCAN_EVERY))
        self.breaker = FailureBreaker(
            int(entry.options.get(OPT_FAILURE_LIMIT, DEFAULT_FAILURE_LIMIT))
        )
        self._cycle = 0
        self._force_rescan = False
        self._probe_attempt = 0
        self._cancel_probe: Callable[[], None] | None = None

    @property
    def _issue_id(self) -> str:
        return f"{ISSUE_POLLING_SUSPENDED}_{self.entry.entry_id}"

    def _raise_issue(self) -> None:
        ir.async_create_issue(
            self.hass, DOMAIN, self._issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_POLLING_SUSPENDED,
            translation_placeholders={"name": self.entry.title},
        )

    def _clear_issue(self) -> None:
        ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)

    def _schedule_probe(self) -> None:
        self._cancel_probe_timer()
        delay = probe_delay(self._probe_attempt)
        _LOGGER.info("MINIMODBUS10: next automatic recovery probe in %s s", delay)
        self._cancel_probe = async_call_later(self.hass, delay, self._async_probe)

    def _cancel_probe_timer(self) -> None:
        if self._cancel_probe is not None:
            self._cancel_probe()
            self._cancel_probe = None

    async def _async_probe(self, _now: datetime | None) -> None:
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

    async def async_shutdown(self) -> None:
        self._cancel_probe_timer()
        await super().async_shutdown()

    async def _async_update_data(self) -> dict[str, Any]:
        if self.breaker.tripped:
            raise UpdateFailed("Polling suspended after too many failures: use 'Restart scan'")
        try:
            async with asyncio.timeout(120):
                if self._force_rescan or should_rescan(self._cycle, self.rescan_every):
                    self._force_rescan = False
                    indoors, outdoors = await self.gateway.scan()
                    if set(indoors) - set(self.indoors) or set(outdoors) - set(self.outdoors):
                        # New units are polled from now on; the platforms add their
                        # entities through add_dynamic() when listeners are notified.
                        # Units that disappeared are kept and simply become unavailable.
                        _LOGGER.info("New units detected: indoor=%s outdoor=%s", indoors, outdoors)
                        self.indoors = sorted(set(self.indoors) | set(indoors))
                        self.outdoors = sorted(set(self.outdoors) | set(outdoors))
                self._cycle += 1
                data = await self.gateway.update(self.indoors, self.outdoors)
                self.breaker.record_success()
                self._probe_attempt = 0
                self._clear_issue()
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
                self._raise_issue()
                self._schedule_probe()
                # The coordinator only notifies on the first failure: push the
                # "polling suspended" state to the entities explicitly.
                self.async_update_listeners()
            raise UpdateFailed(f"MINIMODBUS10 communication error: {err}") from err

    async def async_restart_scan(self) -> None:
        """Clear the failure state, re-read unit presence and resume polling."""
        self._cancel_probe_timer()
        self.breaker.reset()
        self._cycle = 0
        self._force_rescan = True
        self.update_interval = timedelta(seconds=self.entry.data["interval"])
        await self.async_refresh()
