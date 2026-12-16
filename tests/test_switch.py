"""Offline tests for the individual ON shield switch."""
import asyncio
import importlib
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
package = types.ModuleType("_aermec_switch_test")
package.__path__ = [str(ROOT / "custom_components" / "aermec_minimodbus10")]


class SwitchEntity:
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

    def _handle_coordinator_update(self):
        pass


class HomeAssistantError(Exception):
    pass


class ModbusException(Exception):
    pass


switch_module = types.ModuleType("homeassistant.components.switch")
switch_module.SwitchEntity = SwitchEntity
const_module = types.ModuleType("homeassistant.const")
const_module.EntityCategory = types.SimpleNamespace(CONFIG="config")
exceptions_module = types.ModuleType("homeassistant.exceptions")
exceptions_module.HomeAssistantError = HomeAssistantError
coordinator_module = types.ModuleType("homeassistant.helpers.update_coordinator")
coordinator_module.CoordinatorEntity = CoordinatorEntity
pymodbus_exceptions = types.ModuleType("pymodbus.exceptions")
pymodbus_exceptions.ModbusException = ModbusException
entity_module = types.ModuleType("_aermec_switch_test.entity")
entity_module.indoor_device = lambda coordinator, unit: {"unit": unit}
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
    "_aermec_switch_test": package,
    "_aermec_switch_test.entity": entity_module,
    "_aermec_switch_test.coordinator": types.SimpleNamespace(MiniConfigEntry=object, MiniCoordinator=object),
    "homeassistant": types.ModuleType("homeassistant"),
    "homeassistant.components": types.ModuleType("homeassistant.components"),
    "homeassistant.components.switch": switch_module,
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
    platform = importlib.import_module("_aermec_switch_test.switch")


class FakeGateway:
    write_enabled = True

    def __init__(self):
        self.calls = []
        self.error = None

    async def write_on_shield(self, unit, enabled):
        self.calls.append((unit, enabled))
        if self.error:
            raise self.error


class SwitchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.gateway = FakeGateway()
        self.refreshes = 0
        self.coordinator = types.SimpleNamespace(
            gateway=self.gateway,
            indoors=[1, 2],
            last_update_success=True,
            data={"indoor": {1: {"on_shield": False}, 2: {}}},
            entry=types.SimpleNamespace(entry_id="test"),
            async_request_refresh=self.refresh,
        )

    async def refresh(self):
        self.refreshes += 1

    async def test_setup_is_opt_in_and_entities_disabled_by_default(self):
        added = []
        entry = types.SimpleNamespace(runtime_data=self.coordinator)
        self.gateway.write_enabled = False
        await platform.async_setup_entry(None, entry, added.extend)
        self.assertEqual(added, [])
        self.gateway.write_enabled = True
        await platform.async_setup_entry(None, entry, added.extend)
        self.assertEqual(len(added), 2)
        self.assertTrue(all(not entity._attr_entity_registry_enabled_default for entity in added))

    async def test_state_is_read_not_assumed(self):
        entity = platform.OnShieldSwitch(self.coordinator, 1)
        self.assertTrue(entity.available)
        self.assertIs(entity.is_on, False)
        await entity.async_turn_on()
        self.assertEqual(self.gateway.calls, [(1, True)])
        self.assertIs(entity.is_on, False)
        self.assertFalse(entity.available)
        with self.assertRaises(HomeAssistantError):
            await entity.async_turn_off()
        self.coordinator.data["indoor"][1]["on_shield"] = True
        entity._handle_coordinator_update()
        self.assertTrue(entity.available)
        await entity.async_turn_off()
        self.assertEqual(self.gateway.calls[-1], (1, False))
        self.assertIs(entity.is_on, True)
        self.assertFalse(entity.available)
        self.assertEqual(self.refreshes, 2)

    async def test_missing_state_prevents_writes(self):
        entity = platform.OnShieldSwitch(self.coordinator, 2)
        self.assertFalse(entity.available)
        with self.assertRaises(HomeAssistantError):
            await entity.async_turn_on()
        self.assertEqual(self.gateway.calls, [])

    async def test_update_during_write_does_not_clear_pending_state(self):
        entity = platform.OnShieldSwitch(self.coordinator, 1)
        started = asyncio.Event()
        finish = asyncio.Event()

        async def delayed_write(unit, enabled):
            started.set()
            await finish.wait()

        self.gateway.write_on_shield = delayed_write
        task = asyncio.create_task(entity.async_turn_on())
        await started.wait()
        entity._handle_coordinator_update()
        self.assertFalse(entity.available)
        finish.set()
        await task
        self.assertFalse(entity.available)
        self.coordinator.data["indoor"][1]["on_shield"] = True
        entity._handle_coordinator_update()
        self.assertTrue(entity.available)

    async def test_failed_write_refreshes_and_reports_uncertainty(self):
        entity = platform.OnShieldSwitch(self.coordinator, 1)
        self.gateway.error = platform.GatewayError("readback failed")
        with self.assertRaisesRegex(HomeAssistantError, "uncertain"):
            await entity.async_turn_on()
        self.assertEqual(self.gateway.calls, [(1, True)])
        self.assertEqual(self.refreshes, 1)
        self.assertFalse(entity.available)
        self.coordinator.data["indoor"][1] = {}
        entity._handle_coordinator_update()
        self.assertFalse(entity.available)
        self.coordinator.data["indoor"][1]["on_shield"] = True
        entity._handle_coordinator_update()
        self.assertTrue(entity.available)


if __name__ == "__main__":
    unittest.main()
