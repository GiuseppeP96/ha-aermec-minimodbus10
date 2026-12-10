"""Offline protocol and gateway tests; no Home Assistant or network required."""
import asyncio
import importlib
from pathlib import Path
import sys
import types
import unittest

ROOT = Path(__file__).resolve().parents[1]
package = types.ModuleType("aermec_minimodbus10")
package.__path__ = [str(ROOT / "custom_components" / "aermec_minimodbus10")]
sys.modules[package.__name__] = package
p = importlib.import_module("aermec_minimodbus10.protocol")
g = importlib.import_module("aermec_minimodbus10.gateway")


class Response:
    def __init__(self, *, bits=(), registers=(), error=False):
        self.bits, self.registers, self.error = list(bits), list(registers), error

    def isError(self):
        return self.error


class Client:
    connected = True

    def __init__(self):
        self.calls = []

    async def connect(self):
        self.connected = True
        return True

    async def read_coils(self, address, *, count, device_id):
        self.calls.append(("read_coils", address, count, device_id))
        if address == 88:
            return Response(bits=[True] + [False] * 15)
        if address == 120:
            return Response(bits=[True] + [False] * 126 + [True])
        return Response(bits=[False] * count)

    async def read_holding_registers(self, address, *, count, device_id):
        self.calls.append(("read_holding_registers", address, count, device_id))
        if count == 17:
            values = [0xAA, 1, 225, 3] + [0] * 9 + [122, 213, 0, 1]
            return Response(registers=values)
        return Response(registers=[2, 0, 0, 3, 75, 1])

    async def write_registers(self, address, *, values, device_id):
        self.calls.append(("write_registers", address, list(values), device_id))
        return Response()

    def close(self):
        self.connected = False


class ProtocolTests(unittest.TestCase):
    def test_addresses(self):
        self.assertEqual(p.indoor_word(128, 102), 3277)
        self.assertEqual(p.indoor_word(128, 118), 3293)
        self.assertEqual(p.indoor_coil(128, 319), 8447)
        self.assertEqual(p.outdoor_word(16, 3307), 3457)
        self.assertEqual(p.outdoor_coil(16, 8495), 9215)
        with self.assertRaises(ValueError):
            p.indoor_word(0, 102)

    def test_mappings_and_temperatures(self):
        self.assertEqual(p.MODE_READ[5], "auto")
        self.assertEqual(p.MODE_WRITE["auto"], 5)
        self.assertEqual(p.FAN_READ[3], "low")
        self.assertEqual(p.FAN_WRITE["low"], 2)
        self.assertEqual(p.temperature_word(22.5), 225)
        self.assertEqual(p.signed_tenths(65526), -1)
        for value in (15, 31, 22.55, float("nan"), True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                p.temperature_word(value)

    def test_decode(self):
        values = [0xAA, 1, 225, 3] + [0] * 9 + [122, 213, 0, 1]
        self.assertEqual(p.decode_indoor(values)["current_temperature"], 21.3)
        self.assertEqual(p.decode_indoor(values)["outdoor_unit"], 1)
        self.assertEqual(p.decode_indoor(values)["outlet_temperature"], 22)
        with self.assertRaises(ValueError):
            p.decode_indoor(values[:4])


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def test_scan_and_update(self):
        client = Client()
        gateway = g.Gateway(client, 1)
        indoors, outdoors = await gateway.scan()
        self.assertEqual((indoors, outdoors), ([1, 128], [1]))
        data = await gateway.update([1], [1])
        self.assertEqual(data["indoor"][1]["mode"], "cool")
        self.assertEqual(data["outdoor"][1]["ambient_temperature"], 7.5)
        self.assertEqual(data["outdoor"][1]["running_indoor_count"], 2)
        self.assertFalse(data["outdoor"][1]["general_error"])
        self.assertIn(("read_coils", 309, 11, 1), client.calls)

    async def test_outdoor_diagnostic_bits(self):
        client = Client()
        original = client.read_coils

        async def diagnostic_coils(address, *, count, device_id):
            if address == 8488:
                return Response(bits=[False, False, True, True, False, False,
                                      False, False, False, True, True, False])
            return await original(address, count=count, device_id=device_id)

        client.read_coils = diagnostic_coils
        data = await g.Gateway(client, 1).update([], [1])
        outdoor = data["outdoor"][1]
        for key in ("board_communication_error", "phase_sequence_protection",
                    "shutdown_failure", "unit_communication_error"):
            self.assertTrue(outdoor[key], key)
        self.assertFalse(outdoor["general_error"])
        self.assertFalse(outdoor["defrosting"])
        self.assertFalse(any(call[0] == "write_registers" for call in client.calls))

    async def test_writes_opt_in_and_fc16(self):
        client = Client()
        gateway = g.Gateway(client, 3)
        with self.assertRaises(g.GatewayError):
            await gateway.write(1, "power", True)
        self.assertEqual(client.calls, [])
        gateway.write_enabled = True
        await gateway.write(2, "power", True)
        await gateway.write(2, "temperature", 22.5)
        await gateway.write(2, "fan", "low")
        self.assertEqual(client.calls, [
            ("write_registers", 127, [0xAA], 3),
            ("write_registers", 129, [225], 3),
            ("write_registers", 130, [2], 3),
        ])
        with self.assertRaises(ValueError):
            await gateway.write(1, "mode", "invalid")
        with self.assertRaises(ValueError):
            await gateway.write(1, "emergency_stop", True)

    async def test_error_response(self):
        client = Client()
        async def bad(*args, **kwargs):
            return Response(error=True)
        client.read_coils = bad
        with self.assertRaises(g.GatewayError):
            await g.Gateway(client, 1).scan()


class ReliabilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_unit_responses_fail_update(self):
        client = Client()

        async def read(*args, **kwargs):
            return Response(error=True)

        client.read_holding_registers = read
        with self.assertRaises(g.GatewayError):
            await g.Gateway(client, 1).update([1], [1])

    async def test_invalid_optional_limit_does_not_hide_outdoor(self):
        client = Client()
        original = client.read_holding_registers

        async def read(address, *, count, device_id):
            if address in (3302, 3305):
                return Response(registers=[25])
            return await original(address, count=count, device_id=device_id)

        client.read_holding_registers = read
        result = await g.Gateway(client, 1, True).update([], [1])
        self.assertIn(1, result["outdoor"])
        self.assertEqual(result["limits"][1], {})

    async def test_failed_unit_does_not_hide_other_units(self):
        client = Client()
        original = client.read_holding_registers

        async def read(address, *, count, device_id):
            if address == 102:
                return Response(error=True)
            return await original(address, count=count, device_id=device_id)

        client.read_holding_registers = read
        result = await g.Gateway(client, 1).update([1, 2], [1])
        self.assertNotIn(1, result["indoor"])
        self.assertIn(2, result["indoor"])
        self.assertIn(1, result["outdoor"])

    async def test_optional_limit_failure_does_not_hide_outdoor(self):
        client = Client()
        original = client.read_holding_registers

        async def read(address, *, count, device_id):
            if address == 3302:
                return Response(error=True)
            if address == 3305:
                return Response(registers=[80])
            return await original(address, count=count, device_id=device_id)

        client.read_holding_registers = read
        result = await g.Gateway(client, 1, True).update([], [1])
        self.assertIn(1, result["outdoor"])
        self.assertEqual(result["limits"][1], {"demand": 80})

    async def test_transport_failure_recreates_client_without_retrying_write(self):
        clients = []

        class Broken(Client):
            async def write_registers(self, address, *, values, device_id):
                self.calls.append(("write", address))
                raise OSError("connection lost")

        def factory():
            client = Broken() if not clients else Client()
            clients.append(client)
            return client

        gateway = g.Gateway(factory, 1, True)
        with self.assertRaises(g.GatewayError):
            await gateway.write(1, "power", False)
        self.assertEqual(len(clients), 1)
        self.assertEqual(clients[0].calls, [("write", 102)])
        await gateway.scan()
        self.assertEqual(len(clients), 2)

    async def test_cancelled_request_discards_client(self):
        started = asyncio.Event()
        clients = []

        class Hanging(Client):
            async def read_coils(self, address, *, count, device_id):
                started.set()
                await asyncio.Event().wait()

        def factory():
            client = Hanging() if not clients else Client()
            clients.append(client)
            return client

        gateway = g.Gateway(factory, 1)
        task = asyncio.create_task(gateway.scan())
        await started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertIsNone(gateway.client)
        self.assertFalse(clients[0].connected)
        await gateway.scan()
        self.assertEqual(len(clients), 2)


class LimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_system_read_and_all_write_addresses(self):
        client = Client()
        async def read(address, *, count, device_id):
            client.calls.append(("read_holding_registers", address, count, device_id))
            return Response(registers=[75])
        client.read_holding_registers = read
        gateway = g.Gateway(client, 7, True)
        self.assertEqual(await gateway.read_system_limit(2, "capacity"), 75)
        self.assertEqual(await gateway.read_system_limit(16, "demand"), 75)
        await gateway.write_limit(2, "capacity", 30)
        await gateway.write_limit(16, "demand", 0)
        await gateway.write_limit(None, "gateway_demand", 100)
        self.assertEqual(client.calls, [
            ("read_holding_registers", 3312, 1, 7),
            ("read_holding_registers", 3455, 1, 7),
            ("write_registers", 3312, [30], 7),
            ("write_registers", 3455, [0], 7),
            ("write_registers", 3466, [100], 7),
        ])

    async def test_invalid_values_and_disabled_writes(self):
        client = Client()
        gateway = g.Gateway(client, 1)
        with self.assertRaises(g.GatewayError):
            await gateway.write_limit(1, "capacity", 50)
        gateway.write_enabled = True
        for system, kind, value in (
            (1, "capacity", 0), (1, "capacity", 29),
            (1, "demand", 1), (None, "gateway_demand", 29),
            (1, "demand", 30.5), (1, "demand", True),
            (1, "demand", 101), (1, "gateway_demand", 50),
            (None, "demand", 50), (1, "invalid", 50),
            (0, "capacity", 50), (17, "demand", 50),
        ):
            with self.subTest(system=system, kind=kind, value=value):
                with self.assertRaises(ValueError):
                    await gateway.write_limit(system, kind, value)
        self.assertEqual(client.calls, [])

    async def test_limit_read_failures(self):
        client = Client()
        async def short(*args, **kwargs):
            return Response(registers=[])
        client.read_holding_registers = short
        gateway = g.Gateway(client, 1)
        with self.assertRaises(g.GatewayError):
            await gateway.read_system_limit(1, "capacity")
        with self.assertRaises(ValueError):
            await gateway.read_system_limit(1, "gateway_demand")


class ShutdownClient(Client):
    def __init__(self, associations, failed=(), unconfirmed=()):
        super().__init__()
        self.associations = associations
        self.failed = set(failed)
        self.unconfirmed = set(unconfirmed)
        self.written = set()

    async def read_coils(self, address, *, count, device_id):
        self.calls.append(("read_coils", address, count, device_id))
        if address == 120:
            return Response(bits=[n in self.associations for n in range(1, 129)])
        if address == 88:
            return Response(bits=[True] * 16)
        return Response(bits=[False] * count)

    async def read_holding_registers(self, address, *, count, device_id):
        self.calls.append(("read_holding_registers", address, count, device_id))
        if address >= 118 and (address - 118) % 25 == 0:
            return Response(registers=[self.associations[(address - 118) // 25 + 1]])
        if address >= 102 and (address - 102) % 25 == 0:
            unit = (address - 102) // 25 + 1
            return Response(registers=[0x55 if unit in self.written and unit not in self.unconfirmed else 0xAA])
        raise AssertionError(f"Unexpected read: {address}")

    async def write_registers(self, address, *, values, device_id):
        self.calls.append(("write_registers", address, list(values), device_id))
        unit = (address - 102) // 25 + 1
        if unit in self.failed:
            return Response(error=True)
        self.written.add(unit)
        return Response()


class ShutdownTests(unittest.IsolatedAsyncioTestCase):
    async def test_system_only_sends_individual_off_to_associated_units(self):
        client = ShutdownClient({1: 1, 2: 2, 3: 1})
        result = await g.Gateway(client, 1, True).turn_off_indoor_units(1)
        self.assertEqual(result, {"targeted": [1, 3], "failures": {}})
        writes = [call for call in client.calls if call[0] == "write_registers"]
        self.assertEqual(writes, [
            ("write_registers", 102, [0x55], 1),
            ("write_registers", 152, [0x55], 1),
        ])

    async def test_gateway_off_and_partial_outcome(self):
        client = ShutdownClient({1: 1, 2: 2, 3: 2}, failed={2}, unconfirmed={3})
        result = await g.Gateway(client, 1, True).turn_off_indoor_units()
        self.assertEqual(result["targeted"], [1, 2, 3])
        self.assertEqual(set(result["failures"]), {2, 3})
        self.assertIn("write failed", result["failures"][2])
        self.assertIn("not confirmed", result["failures"][3])

    async def test_unknown_association_aborts_before_any_write(self):
        client = ShutdownClient({1: 1, 2: 0})
        with self.assertRaises(g.GatewayError):
            await g.Gateway(client, 1, True).turn_off_indoor_units(1)
        self.assertFalse(any(call[0] == "write_registers" for call in client.calls))

    async def test_disabled_writes_abort_before_any_request(self):
        client = ShutdownClient({1: 1})
        with self.assertRaises(g.GatewayError):
            await g.Gateway(client, 1).turn_off_indoor_units()
        self.assertEqual(client.calls, [])


if __name__ == "__main__":
    unittest.main()
