"""Offline configuration flow tests with minimal Home Assistant stubs."""
import importlib
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
package = types.ModuleType("_aermec_flow_test")
package.__path__ = [str(ROOT / "custom_components" / "aermec_minimodbus10")]


class ConfigFlow:
    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__()

    def async_show_form(self, **kwargs):
        return kwargs

    def _get_reconfigure_entry(self):
        return self.entry

    def _async_current_entries(self):
        return self.entries

    def async_abort(self, **kwargs):
        return {"type": "abort", **kwargs}

    def async_update_reload_and_abort(self, entry, **kwargs):
        return {"type": "updated", "entry": entry, **kwargs}


class NumberSelector:
    def __init__(self, config):
        self.config = config

    def __call__(self, value):
        return value


vol = types.ModuleType("probatio")
vol.Required = lambda key, **kwargs: key
vol.Schema = lambda schema: schema
vol.All = lambda *args: args
vol.Coerce = lambda value: value
vol.Range = lambda **kwargs: kwargs
vol.Length = lambda **kwargs: kwargs
vol.In = lambda values: values
config_entries = types.ModuleType("homeassistant.config_entries")
config_entries.ConfigFlow = ConfigFlow
config_entries.ConfigFlowResult = dict
config_entries.ConfigEntry = object
config_entries.OptionsFlowWithReload = type('OptionsFlowWithReload', (), {})
const = types.ModuleType("homeassistant.const")
const.CONF_HOST, const.CONF_NAME, const.CONF_PORT = "host", "name", "port"
selector = types.ModuleType("homeassistant.helpers.selector")
selector.NumberSelector = NumberSelector
selector.NumberSelectorConfig = lambda **kwargs: kwargs
selector.NumberSelectorMode = types.SimpleNamespace(BOX="box")
cloud_mqtt = types.ModuleType("_aermec_flow_test.cloud_mqtt")
cloud_mqtt.MqttOptionsFlow = config_entries.OptionsFlowWithReload
stubs = {
    "_aermec_flow_test": package,
    "_aermec_flow_test.cloud_mqtt": cloud_mqtt,
    "probatio": vol,
    "homeassistant": types.ModuleType("homeassistant"),
    "homeassistant.config_entries": config_entries,
    "homeassistant.const": const,
    "homeassistant.helpers": types.ModuleType("homeassistant.helpers"),
    "homeassistant.core": types.SimpleNamespace(callback=lambda f: f),
    "homeassistant.helpers.selector": selector,
}
with patch.dict(sys.modules, stubs):
    flow_module = importlib.import_module("_aermec_flow_test.config_flow")


class ConfigFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_slave_selector_is_numeric_box(self):
        form = await flow_module.MiniModbusConfigFlow().async_step_user()
        field = form["data_schema"]["slave"]
        self.assertIsInstance(field, NumberSelector)
        self.assertEqual(field.config, {"min": 1, "max": 247, "step": 1, "mode": "box"})

    async def test_valid_addresses_are_normalized_to_int(self):
        for value in (1, 1.0, 247, 247.0):
            with self.subTest(value=value):
                flow = flow_module.MiniModbusConfigFlow()
                result = await flow.async_step_user({"slave": value, "transport": "serial"})
                self.assertEqual(result["step_id"], "connection")
                self.assertIs(type(flow._settings["slave"]), int)
                self.assertEqual(flow._settings["slave"], value)

    async def test_invalid_addresses_show_error(self):
        for value in (0, 248, 1.5, True, "1", float("nan"), float("inf")):
            with self.subTest(value=value):
                flow = flow_module.MiniModbusConfigFlow()
                result = await flow.async_step_user({"slave": value, "transport": "serial"})
                self.assertEqual(result["step_id"], "user")
                self.assertEqual(result["errors"], {"slave": "invalid_slave"})


class ReconfigureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.data = {
            "name": "Gateway", "transport": "tcp", "slave": 1,
            "interval": 60, "write_enabled": False, "host": "old.local", "port": 502,
        }
        self.entry = types.SimpleNamespace(
            entry_id="existing", unique_id="tcp:old.local:502:1", data=self.data
        )
        self.flow = flow_module.MiniModbusConfigFlow()
        self.flow.entry = self.entry
        self.flow.entries = [self.entry]
        patcher = patch.object(flow_module, "async_test_connection", return_value=None)
        self.test_connection = patcher.start()
        self.addCleanup(patcher.stop)

    async def test_unreachable_gateway_keeps_form_and_entry(self):
        self.test_connection.return_value = "cannot_connect"
        await self.flow.async_step_reconfigure({
            "name": "Gateway", "transport": "tcp", "slave": 1,
            "interval": 60, "write_enabled": False,
        })
        result = await self.flow.async_step_reconfigure_connection(
            {"host": "down.local", "port": 502}
        )
        self.assertEqual(result["step_id"], "reconfigure_connection")
        self.assertEqual(result["errors"], {"base": "cannot_connect"})
        self.assertEqual(self.entry.data, self.data)

    async def test_reconfigure_existing_connection(self):
        form = await self.flow.async_step_reconfigure()
        self.assertEqual(form["step_id"], "reconfigure")
        settings = {key: self.data[key] for key in (
            "name", "transport", "slave", "interval", "write_enabled"
        )}
        settings.update(slave=2.0, interval=120)
        form = await self.flow.async_step_reconfigure(settings)
        self.assertEqual(form["step_id"], "reconfigure_connection")
        result = await self.flow.async_step_reconfigure_connection(
            {"host": "New.Local", "port": 502}
        )
        self.assertIs(result["entry"], self.entry)
        self.assertEqual(result["unique_id"], "tcp:new.local:502:2")
        self.assertEqual(result["data"]["slave"], 2)
        self.assertIs(type(result["data"]["slave"]), int)
        self.assertEqual(result["data"]["interval"], 120)
        self.assertFalse(result["data"]["write_enabled"])

    async def test_switch_transport_and_prevent_duplicate(self):
        self.flow.entries.append(types.SimpleNamespace(
            entry_id="other", unique_id="serial:/dev/ttyUSB0:1"
        ))
        settings = {
            "name": "Gateway", "transport": "serial", "slave": 1,
            "interval": 60, "write_enabled": False,
        }
        await self.flow.async_step_reconfigure(settings)
        result = await self.flow.async_step_reconfigure_connection(
            {"serial_port": "/dev/ttyUSB0", "baudrate": 9600}
        )
        self.assertEqual(result, {"type": "abort", "reason": "already_configured"})
        result = await self.flow.async_step_reconfigure_connection(
            {"serial_port": "/dev/ttyUSB1", "baudrate": 19200}
        )
        self.assertEqual(result["unique_id"], "serial:/dev/ttyUSB1:1")
        self.assertNotIn("host", result["data"])

    async def test_invalid_slave_does_not_update_entry(self):
        settings = {
            "name": "Gateway", "transport": "tcp", "slave": 1.5,
            "interval": 60, "write_enabled": False,
        }
        result = await self.flow.async_step_reconfigure(settings)
        self.assertEqual(result["errors"], {"slave": "invalid_slave"})
        self.assertEqual(self.entry.data, self.data)


if __name__ == "__main__":
    unittest.main()
