"""Configuration flow for MINIMODBUS10."""
from __future__ import annotations

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.helpers.selector import NumberSelector, NumberSelectorConfig, NumberSelectorMode
from .const import DOMAIN


class MiniModbusConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up a MINIMODBUS10 gateway."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            slave = user_input["slave"]
            if (isinstance(slave, bool) or not isinstance(slave, (int, float))
                    or not 1 <= slave <= 247 or int(slave) != slave):
                errors["slave"] = "invalid_slave"
            else:
                self._settings = {**user_input, "slave": int(slave)}
                return await self.async_step_connection()
        return self.async_show_form(
            step_id="user",
            errors=errors,
            data_schema=vol.Schema({
                vol.Required(CONF_NAME, default="Aermec MINIMODBUS10"): str,
                vol.Required("transport", default="serial"): vol.In(["serial", "tcp", "rtu_tcp"]),
                vol.Required("slave", default=1): NumberSelector(
                    NumberSelectorConfig(min=1, max=247, step=1, mode=NumberSelectorMode.BOX)
                ),
                vol.Required("interval", default=60): vol.All(vol.Coerce(int), vol.Range(min=10, max=3600)),
                vol.Required("write_enabled", default=False): bool,
            }),
        )

    async def async_step_connection(self, user_input=None):
        serial = self._settings["transport"] == "serial"
        if user_input is not None:
            data = {**self._settings, **user_input}
            address = data["serial_port"] if serial else f'{data[CONF_HOST].lower()}:{data[CONF_PORT]}'
            await self.async_set_unique_id(f'{data["transport"]}:{address}:{data["slave"]}')
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title=data[CONF_NAME], data=data)
        if serial:
            schema = {
                vol.Required("serial_port"): vol.All(str, vol.Length(min=1)),
                vol.Required("baudrate", default=9600): vol.In([4800, 9600, 19200, 38400]),
            }
        else:
            schema = {
                vol.Required(CONF_HOST): vol.All(str, vol.Length(min=1)),
                vol.Required(CONF_PORT, default=502): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
            }
        return self.async_show_form(step_id="connection", data_schema=vol.Schema(schema))
