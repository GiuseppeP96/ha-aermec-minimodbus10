"""Config flow against a real Home Assistant core."""
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.aermec_minimodbus10.const import DOMAIN

SETTINGS = {
    "name": "Test gateway", "transport": "tcp", "slave": 1,
    "interval": 60, "write_enabled": False,
}
CONNECTION = {"host": "192.0.2.1", "port": 502}


class Response:
    bits = [True]
    registers = []

    def isError(self):
        return False


class ReachableClient:
    connected = True

    async def connect(self):
        return True

    def close(self):
        pass

    async def read_coils(self, address, *, count, device_id):
        return Response()


class UnreachableClient(ReachableClient):
    connected = False

    async def connect(self):
        return False


def _patch_client(client):
    return patch(
        "custom_components.aermec_minimodbus10.client.AsyncModbusTcpClient",
        return_value=client,
    )


async def _to_connection_step(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], SETTINGS)
    assert result["step_id"] == "connection"
    return result


async def test_flow_creates_entry_when_gateway_answers(hass):
    result = await _to_connection_step(hass)
    with _patch_client(ReachableClient()), patch(
        "custom_components.aermec_minimodbus10.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], CONNECTION)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["host"] == "192.0.2.1"
    assert result["data"]["slave"] == 1


async def test_flow_shows_error_then_recovers(hass):
    result = await _to_connection_step(hass)
    with _patch_client(UnreachableClient()):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], CONNECTION)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "connection"
    assert result["errors"] == {"base": "cannot_connect"}

    with _patch_client(ReachableClient()), patch(
        "custom_components.aermec_minimodbus10.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], CONNECTION)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_flow_aborts_on_duplicate(hass):
    MockConfigEntry(domain=DOMAIN, unique_id="tcp:192.0.2.1:502:1", data={}).add_to_hass(hass)
    result = await _to_connection_step(hass)
    with _patch_client(ReachableClient()):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], CONNECTION)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
