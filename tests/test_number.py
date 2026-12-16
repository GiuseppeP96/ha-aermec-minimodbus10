"""Offline tests for number entities using Home Assistant stubs."""
import importlib
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
package = types.ModuleType("_aermec_number_test")
package.__path__ = [str(ROOT / "custom_components" / "aermec_minimodbus10")]


class NumberEntity:
    def async_write_ha_state(self):
        pass


class CoordinatorEntity:
    def __class_getitem__(cls, item):
        return cls

    def __init__(self, coordinator):
        self.coordinator = coordinator

    @property
    def available(self):
        return self.coordinator.last_update_success


class HomeAssistantError(Exception):
    pass


class ModbusException(Exception):
    pass


number_module = types.ModuleType("homeassistant.components.number")
number_module.NumberEntity = NumberEntity
number_module.NumberMode = types.SimpleNamespace(BOX="box")
const_module = types.ModuleType("homeassistant.const")
const_module.EntityCategory = types.SimpleNamespace(CONFIG="config")
const_module.PERCENTAGE = "%"
exceptions_module = types.ModuleType("homeassistant.exceptions")
exceptions_module.HomeAssistantError = HomeAssistantError
coordinator_module = types.ModuleType("homeassistant.helpers.update_coordinator")
coordinator_module.CoordinatorEntity = CoordinatorEntity
pymodbus_exceptions = types.ModuleType("pymodbus.exceptions")
pymodbus_exceptions.ModbusException = ModbusException
entity_module = types.ModuleType("_aermec_number_test.entity")
entity_module.gateway_device = lambda coordinator: {"scope": "gateway"}
entity_module.outdoor_device = lambda coordinator, system: {"system": system}
def _add_dynamic(entry, async_add_entities, factory):
    coordinator = entry.runtime_data
    new = []
    for kind, units in (("indoor", getattr(coordinator, "indoors", [])), ("outdoor", getattr(coordinator, "outdoors", []))):
        for unit in units:
            new.extend(factory(kind, unit))
    if new:
        async_add_entities(new)


entity_module.add_dynamic = _add_dynamic
stubs = {
    "_aermec_number_test": package,
    "_aermec_number_test.entity": entity_module,
    "_aermec_number_test.coordinator": types.SimpleNamespace(MiniConfigEntry=object, MiniCoordinator=object),
    "homeassistant": types.ModuleType("homeassistant"),
    "homeassistant.components": types.ModuleType("homeassistant.components"),
    "homeassistant.components.number": number_module,
    "homeassistant.const": const_module,
    "homeassistant.exceptions": exceptions_module,
    "homeassistant.helpers": types.ModuleType("homeassistant.helpers"),
    "homeassistant.helpers.entity": types.SimpleNamespace(Entity=object),
    "homeassistant.config_entries": types.SimpleNamespace(ConfigEntry=object),
    "homeassistant.core": types.SimpleNamespace(HomeAssistant=object),
    "homeassistant.helpers.entity_platform": types.SimpleNamespace(AddEntitiesCallback=object),
    "homeassistant.helpers.update_coordinator": coordinator_module,
    "pymodbus": types.ModuleType("pymodbus"),
    "pymodbus.exceptions": pymodbus_exceptions,
}
with patch.dict(sys.modules, stubs):
    platform = importlib.import_module("_aermec_number_test.number")


class FakeGateway:
    write_enabled = True

    def __init__(self):
        self.calls = []

    async def write_limit(self, system, kind, value):
        self.calls.append(("write", system, kind, value))


class NumberTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.gateway = FakeGateway()
        self.refreshes = 0
        self.coordinator = types.SimpleNamespace(
            gateway=self.gateway, outdoors=[1, 2], last_update_success=True,
            data={"outdoor": {2: {}}, "limits": {2: {"capacity": 75}}},
            entry=types.SimpleNamespace(entry_id="test"),
            async_request_refresh=self.refresh,
        )

    async def refresh(self):
        self.refreshes += 1

    async def test_setup_requires_write_opt_in(self):
        added = []
        entry = types.SimpleNamespace(runtime_data=self.coordinator)
        self.gateway.write_enabled = False
        await platform.async_setup_entry(None, entry, lambda *args, **kwargs: added.append(args))
        self.assertEqual(added, [])
        self.gateway.write_enabled = True
        await platform.async_setup_entry(None, entry, lambda *args, **kwargs: added.append(args))
        entities = [item for args in added for item in args[0]]
        self.assertEqual(len(entities), 5)
        self.assertTrue(all(not item._attr_entity_registry_enabled_default for item in entities))

    async def test_system_state_is_read_not_assumed(self):
        entity = platform.SystemLimit(self.coordinator, 2, "capacity")
        self.assertTrue(entity.available)
        self.assertEqual(entity.native_value, 75)
        await entity.async_set_native_value(50)
        self.assertEqual(entity.native_value, 75)
        self.assertEqual(self.gateway.calls, [("write", 2, "capacity", 50)])
        self.assertEqual(self.refreshes, 1)
        self.coordinator.data["limits"][2] = {}
        self.assertFalse(entity.available)
        with self.assertRaises(HomeAssistantError):
            await entity.async_set_native_value(50)

    async def test_global_is_last_command_not_readback(self):
        entity = platform.GatewayDemandLimit(self.coordinator)
        self.assertIsNone(entity._attr_native_value)
        await entity.async_set_native_value(60)
        self.assertEqual(self.gateway.calls, [("write", None, "gateway_demand", 60)])
        self.assertEqual(entity._attr_native_value, 60)
        self.assertEqual(entity._attr_extra_state_attributes["value_is"], "last_acknowledged_command_not_readback")


if __name__ == "__main__":
    unittest.main()
