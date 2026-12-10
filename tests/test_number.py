"""Isolated tests for number entity logic; Home Assistant is stubbed."""
import importlib
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
package = types.ModuleType("_aermec_number_test")
package.__path__ = [str(ROOT / "custom_components" / "aermec_minimodbus10")]

number_module = types.ModuleType("homeassistant.components.number")


class NumberEntity:
    def async_write_ha_state(self):
        pass


class NumberMode:
    BOX = "box"


number_module.NumberEntity = NumberEntity
number_module.NumberMode = NumberMode
const_module = types.ModuleType("homeassistant.const")
const_module.EntityCategory = types.SimpleNamespace(CONFIG="config")
const_module.PERCENTAGE = "%"
exceptions_module = types.ModuleType("homeassistant.exceptions")


class HomeAssistantError(Exception):
    pass


exceptions_module.HomeAssistantError = HomeAssistantError
pymodbus_exceptions = types.ModuleType("pymodbus.exceptions")


class ModbusException(Exception):
    pass


pymodbus_exceptions.ModbusException = ModbusException
entity_module = types.ModuleType("_aermec_number_test.entity")
entity_module.gateway_device = lambda coordinator: {"scope": "gateway"}
entity_module.outdoor_device = lambda coordinator, system: {"system": system}
stubs = {
    "_aermec_number_test": package,
    "_aermec_number_test.entity": entity_module,
    "homeassistant": types.ModuleType("homeassistant"),
    "homeassistant.components": types.ModuleType("homeassistant.components"),
    "homeassistant.components.number": number_module,
    "homeassistant.const": const_module,
    "homeassistant.exceptions": exceptions_module,
    "pymodbus": types.ModuleType("pymodbus"),
    "pymodbus.exceptions": pymodbus_exceptions,
}
with patch.dict(sys.modules, stubs):
    platform = importlib.import_module("_aermec_number_test.number")
    gateway_module = importlib.import_module("_aermec_number_test.gateway")


class FakeGateway:
    write_enabled = True

    def __init__(self):
        self.value = 75
        self.calls = []

    async def read_system_limit(self, system, kind):
        self.calls.append(("read", system, kind))
        if isinstance(self.value, Exception):
            raise self.value
        return self.value

    async def write_limit(self, system, kind, value):
        self.calls.append(("write", system, kind, value))


class NumberTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.gateway = FakeGateway()
        self.coordinator = types.SimpleNamespace(
            gateway=self.gateway, outdoors=[1, 2],
            entry=types.SimpleNamespace(entry_id="test"),
        )

    async def test_setup_requires_write_opt_in(self):
        added = []
        entry = types.SimpleNamespace(runtime_data=self.coordinator)
        self.gateway.write_enabled = False
        await platform.async_setup_entry(None, entry, lambda *args, **kwargs: added.append(args))
        self.assertEqual(added, [])
        self.gateway.write_enabled = True
        await platform.async_setup_entry(None, entry, lambda *args, **kwargs: added.append(args))
        self.assertEqual(len(added[0][0]), 5)
        self.assertTrue(all(not item._attr_entity_registry_enabled_default for item in added[0][0]))

    async def test_system_state_is_read_not_assumed(self):
        entity = platform.SystemLimit(self.coordinator, 2, "capacity")
        await entity.async_update()
        self.assertEqual(entity._attr_native_value, 75)
        await entity.async_set_native_value(50)
        self.assertEqual(entity._attr_native_value, 75)
        self.assertEqual(self.gateway.calls[-2:], [
            ("write", 2, "capacity", 50), ("read", 2, "capacity")
        ])
        self.gateway.value = gateway_module.GatewayError("unavailable")
        await entity.async_update()
        self.assertIsNone(entity._attr_native_value)

    async def test_global_is_write_only(self):
        entity = platform.GatewayDemandLimit(self.coordinator)
        await entity.async_set_native_value(60)
        self.assertEqual(self.gateway.calls, [("write", None, "gateway_demand", 60)])
        self.assertIsNone(entity._attr_native_value)


if __name__ == "__main__":
    unittest.main()
