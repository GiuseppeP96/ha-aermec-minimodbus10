"""Coordinator behaviour against a real Home Assistant core and a fake Modbus client."""
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.aermec_minimodbus10.const import DOMAIN
from custom_components.aermec_minimodbus10.protocol import INDOOR_PRESENCE_COIL


class Response:
    def __init__(self, *, bits=(), registers=()):
        self.bits, self.registers = list(bits), list(registers)

    def isError(self):
        return False


class FakeClient:
    """One indoor unit and one outdoor system; can be switched off."""

    def __init__(self):
        self.connected = True
        self.fail = False
        self.second_indoor = False

    async def connect(self):
        self.connected = True
        return True

    def close(self):
        self.connected = False

    async def read_coils(self, address, *, count, device_id):
        if self.fail:
            raise OSError("bus down")
        if address == INDOOR_PRESENCE_COIL and self.second_indoor and count > 1:
            return Response(bits=[True, True] + [False] * (count - 2))
        if address in (88, 120):
            return Response(bits=[True] + [False] * (count - 1))
        return Response(bits=[False] * count)

    async def read_holding_registers(self, address, *, count, device_id):
        if self.fail:
            raise OSError("bus down")
        if count == 17:
            return Response(registers=[0xAA, 1, 225, 3] + [0] * 9 + [122, 213, 0, 1])
        return Response(registers=[2, 0, 0, 3, 75, 1][:count])


@pytest.fixture
def client():
    fake = FakeClient()
    with patch("custom_components.aermec_minimodbus10.client.AsyncModbusTcpClient", return_value=fake):
        yield fake


@pytest.fixture
async def entry(hass, client):
    config = MockConfigEntry(
        domain=DOMAIN,
        title="Test gateway",
        unique_id="tcp:192.0.2.1:502:1",
        data={
            "name": "Test gateway", "transport": "tcp", "host": "192.0.2.1",
            "port": 502, "slave": 1, "interval": 60, "write_enabled": False,
        },
    )
    config.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config.entry_id)
    await hass.async_block_till_done()
    return config


def _entity_id(hass, entry, platform, suffix):
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{suffix}")
    assert entity_id is not None, f"{platform} {suffix} not registered"
    return entity_id


async def test_setup_loads_and_creates_entities(hass, entry):
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get(_entity_id(hass, entry, "climate", "indoor_1_climate")) is not None
    suspended = hass.states.get(_entity_id(hass, entry, "binary_sensor", "gateway_polling_suspended"))
    assert suspended.state == "off"
    assert hass.states.get(_entity_id(hass, entry, "button", "gateway_restart_scan")) is not None


async def test_polling_suspends_after_five_failed_cycles(hass, entry, client):
    coordinator = entry.runtime_data
    client.fail = True
    for _ in range(5):
        await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.breaker.tripped
    assert coordinator.update_interval is None
    suspended = hass.states.get(_entity_id(hass, entry, "binary_sensor", "gateway_polling_suspended"))
    assert suspended.state == "on"
    assert suspended.attributes["consecutive_failures"] == 5
    # The restart button must stay usable while polling is suspended.
    button = hass.states.get(_entity_id(hass, entry, "button", "gateway_restart_scan"))
    assert button.state != "unavailable"


async def test_restart_button_resumes_polling(hass, entry, client):
    coordinator = entry.runtime_data
    client.fail = True
    for _ in range(5):
        await coordinator.async_refresh()
    assert coordinator.breaker.tripped

    client.fail = False
    await hass.services.async_call(
        "button", "press",
        {"entity_id": _entity_id(hass, entry, "button", "gateway_restart_scan")},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert not coordinator.breaker.tripped
    assert coordinator.update_interval is not None
    assert coordinator.last_update_success
    suspended = hass.states.get(_entity_id(hass, entry, "binary_sensor", "gateway_polling_suspended"))
    assert suspended.state == "off"


async def test_probe_keeps_waiting_then_resumes(hass, entry, client):
    coordinator = entry.runtime_data
    client.fail = True
    for _ in range(5):
        await coordinator.async_refresh()
    assert coordinator.breaker.tripped

    # Bus still down: the probe fails, the attempt counter grows, polling stays suspended.
    await coordinator._async_probe(None)
    assert coordinator.breaker.tripped
    assert coordinator._probe_attempt == 1
    assert coordinator._cancel_probe is not None  # next probe already scheduled

    # Bus back: the probe resumes polling and clears the attempt counter.
    client.fail = False
    await coordinator._async_probe(None)
    await hass.async_block_till_done()
    assert not coordinator.breaker.tripped
    assert coordinator._probe_attempt == 0
    assert coordinator.update_interval is not None
    assert coordinator.last_update_success


async def test_unload_cancels_pending_probe(hass, entry, client):
    coordinator = entry.runtime_data
    client.fail = True
    for _ in range(5):
        await coordinator.async_refresh()
    assert coordinator._cancel_probe is not None

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.NOT_LOADED
    assert coordinator._cancel_probe is None


async def test_diagnostics_redacts_connection_details(hass, entry):
    from custom_components.aermec_minimodbus10.diagnostics import async_get_config_entry_diagnostics

    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["entry"]["host"] == "**REDACTED**"
    assert "192.0.2.1" not in str(result["entry"])
    assert result["polling"]["suspended"] is False
    assert result["polling"]["failure_limit"] == 5
    assert "units" in result and "data" in result


async def test_repair_issue_raised_and_cleared(hass, entry, client):
    from homeassistant.helpers import issue_registry as ir

    coordinator = entry.runtime_data
    issue_id = f"polling_suspended_{entry.entry_id}"
    registry = ir.async_get(hass)
    assert registry.async_get_issue(DOMAIN, issue_id) is None

    client.fail = True
    for _ in range(5):
        await coordinator.async_refresh()
    assert registry.async_get_issue(DOMAIN, issue_id) is not None

    client.fail = False
    await coordinator.async_restart_scan()
    assert registry.async_get_issue(DOMAIN, issue_id) is None


async def test_options_change_failure_limit(hass, entry, client):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "polling"}
    )
    assert result["step_id"] == "polling"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"failure_limit": 2, "rescan_every": 3}
    )
    assert result["type"].name == "CREATE_ENTRY"
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    assert coordinator.breaker.limit == 2
    assert coordinator.rescan_every == 3


async def test_new_unit_gets_entities_without_reload(hass, entry, client):
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("climate", DOMAIN, f"{entry.entry_id}_indoor_2_climate") is None

    client.second_indoor = True
    await coordinator.async_restart_scan()
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data is coordinator  # same object: the entry was not reloaded
    assert coordinator.indoors == [1, 2]
    assert hass.states.get(_entity_id(hass, entry, "climate", "indoor_2_climate")) is not None


async def test_only_stale_devices_can_be_removed(hass, entry):
    from homeassistant.helpers import device_registry as dr
    from custom_components.aermec_minimodbus10 import async_remove_config_entry_device

    from custom_components.aermec_minimodbus10.entity import find_device

    registry = dr.async_get(hass)
    live = find_device(registry, (DOMAIN, f"{entry.entry_id}_indoor_1"), entry.entry_id)
    assert live is not None
    assert await async_remove_config_entry_device(hass, entry, live) is False

    stale = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"{entry.entry_id}_indoor_9")},
    )
    assert await async_remove_config_entry_device(hass, entry, stale) is True
