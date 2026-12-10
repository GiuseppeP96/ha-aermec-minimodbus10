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


if __name__ == "__main__":
    unittest.main()
