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


class NumberSelector:
    def __init__(self, config):
        self.config = config

    def __call__(self, value):
        return value


vol = types.ModuleType("voluptuous")
vol.Required = lambda key, **kwargs: key
vol.Schema = lambda schema: schema
vol.All = lambda *args: args
vol.Coerce = lambda value: value
vol.Range = lambda **kwargs: kwargs
vol.Length = lambda **kwargs: kwargs
vol.In = lambda values: values
config_entries = types.ModuleType("homeassistant.config_entries")
config_entries.ConfigFlow = ConfigFlow
const = types.ModuleType("homeassistant.const")
const.CONF_HOST, const.CONF_NAME, const.CONF_PORT = "host", "name", "port"
selector = types.ModuleType("homeassistant.helpers.selector")
selector.NumberSelector = NumberSelector
selector.NumberSelectorConfig = lambda **kwargs: kwargs
selector.NumberSelectorMode = types.SimpleNamespace(BOX="box")
stubs = {
    "_aermec_flow_test": package,
    "voluptuous": vol,
    "homeassistant": types.ModuleType("homeassistant"),
    "homeassistant.config_entries": config_entries,
    "homeassistant.const": const,
    "homeassistant.helpers": types.ModuleType("homeassistant.helpers"),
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


if __name__ == "__main__":
    unittest.main()
