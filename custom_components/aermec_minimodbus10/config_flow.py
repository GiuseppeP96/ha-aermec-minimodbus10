"""Configuration flow for MINIMODBUS10."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import probatio as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.selector import NumberSelector, NumberSelectorConfig, NumberSelectorMode

from .cloud_mqtt import MqttOptionsFlow
from .const import (
    DEFAULT_FAILURE_LIMIT,
    DEFAULT_RESCAN_EVERY,
    DOMAIN,
    OPT_FAILURE_LIMIT,
    OPT_RESCAN_EVERY,
)


def _settings_schema(defaults: Mapping[str, Any]) -> vol.Schema:
    return vol.Schema({
        vol.Required(CONF_NAME, default=defaults.get(CONF_NAME, "Aermec MINIMODBUS10")): str,
        vol.Required("transport", default=defaults.get("transport", "serial")): vol.In(["serial", "tcp", "rtu_tcp"]),
        vol.Required("slave", default=defaults.get("slave", 1)): NumberSelector(
            NumberSelectorConfig(min=1, max=247, step=1, mode=NumberSelectorMode.BOX)
        ),
        vol.Required("interval", default=defaults.get("interval", 60)): vol.All(vol.Coerce(int), vol.Range(min=10, max=3600)),
        vol.Required("write_enabled", default=defaults.get("write_enabled", False)): bool,
    })


def _connection_schema(transport: str, defaults: Mapping[str, Any]) -> vol.Schema:
    if transport == "serial":
        return vol.Schema({
            vol.Required("serial_port", default=defaults.get("serial_port", "")): vol.All(str, vol.Length(min=1)),
            vol.Required("baudrate", default=defaults.get("baudrate", 9600)): vol.In([4800, 9600, 19200, 38400]),
        })
    return vol.Schema({
        vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): vol.All(str, vol.Length(min=1)),
        vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, 502)): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
    })


def _valid_slave(slave: Any) -> bool:
    return bool(
        not isinstance(slave, bool)
        and isinstance(slave, (int, float))
        and 1 <= slave <= 247
        and int(slave) == slave
    )


async def async_test_connection(data: Mapping[str, Any]) -> str | None:
    """Return None if the gateway answers a minimal read, otherwise an error key."""
    from .client import make_client
    from .gateway import Gateway

    gateway = Gateway(lambda: make_client(data), data["slave"])
    try:
        return None if await gateway.probe() else "cannot_connect"
    except Exception:  # noqa: BLE001 - any failure must surface as a form error
        return "cannot_connect"
    finally:
        gateway.close()


def _gateway_unique_id(data: Mapping[str, Any]) -> str:
    address = data["serial_port"] if data["transport"] == "serial" else f'{data[CONF_HOST].lower()}:{data[CONF_PORT]}'
    return f'{data["transport"]}:{address}:{data["slave"]}'


class MiniOptionsFlow(MqttOptionsFlow):
    """Tune the failure threshold and the rescan frequency from the UI."""

    async def async_step_polling(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                data={
                    **self.config_entry.options,
                    OPT_FAILURE_LIMIT: int(user_input[OPT_FAILURE_LIMIT]),
                    OPT_RESCAN_EVERY: int(user_input[OPT_RESCAN_EVERY]),
                }
            )
        options = self.config_entry.options
        schema = vol.Schema({
            vol.Required(
                OPT_FAILURE_LIMIT, default=options.get(OPT_FAILURE_LIMIT, DEFAULT_FAILURE_LIMIT)
            ): vol.All(vol.Coerce(int), vol.Range(min=1, max=50)),
            vol.Required(
                OPT_RESCAN_EVERY, default=options.get(OPT_RESCAN_EVERY, DEFAULT_RESCAN_EVERY)
            ): vol.All(vol.Coerce(int), vol.Range(min=1, max=1000)),
        })
        return self.async_show_form(step_id="polling", data_schema=schema)


class MiniModbusConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up or reconfigure a MINIMODBUS10 gateway."""

    VERSION = 1
    _settings: dict[str, Any]

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> MiniOptionsFlow:
        return MiniOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if not _valid_slave(user_input["slave"]):
                errors["slave"] = "invalid_slave"
            else:
                self._settings = {**user_input, "slave": int(user_input["slave"])}
                return await self.async_step_connection()
        return self.async_show_form(
            step_id="user", errors=errors, data_schema=_settings_schema(user_input or {}),
        )

    async def async_step_connection(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            data = {**self._settings, **user_input}
            await self.async_set_unique_id(_gateway_unique_id(data))
            self._abort_if_unique_id_configured()
            if error := await async_test_connection(data):
                return self.async_show_form(
                    step_id="connection", errors={"base": error},
                    data_schema=_connection_schema(self._settings["transport"], user_input),
                )
            return self.async_create_entry(title=data[CONF_NAME], data=data)
        return self.async_show_form(
            step_id="connection",
            data_schema=_connection_schema(self._settings["transport"], {}),
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            if not _valid_slave(user_input["slave"]):
                errors["slave"] = "invalid_slave"
            else:
                self._settings = {**user_input, "slave": int(user_input["slave"])}
                return await self.async_step_reconfigure_connection()
        return self.async_show_form(
            step_id="reconfigure", errors=errors,
            data_schema=_settings_schema(user_input if user_input is not None else entry.data),
        )

    async def async_step_reconfigure_connection(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            data = {**self._settings, **user_input}
            unique_id = _gateway_unique_id(data)
            if any(
                other.entry_id != entry.entry_id and other.unique_id == unique_id
                for other in self._async_current_entries()
            ):
                return self.async_abort(reason="already_configured")
            if error := await async_test_connection(data):
                return self.async_show_form(
                    step_id="reconfigure_connection", errors={"base": error},
                    data_schema=_connection_schema(self._settings["transport"], user_input),
                )
            return self.async_update_reload_and_abort(
                entry, data=data, unique_id=unique_id, title=data[CONF_NAME]
            )
        defaults = entry.data if entry.data["transport"] == self._settings["transport"] else {}
        return self.async_show_form(
            step_id="reconfigure_connection",
            data_schema=_connection_schema(self._settings["transport"], defaults),
        )
