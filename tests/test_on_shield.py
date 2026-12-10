"""Offline tests for individual ON shielding; no network or equipment."""
import unittest

from test_gateway import Client, Response, g


class ShieldClient(Client):
    def __init__(self):
        super().__init__()
        self.shields = {}
        self.fail_read = False
        self.short_read = False
        self.ignore_write = False

    async def read_coils(self, address, *, count, device_id):
        if address >= 305 and (address - 305) % 64 == 0 and count == 1:
            self.calls.append(("read_coils", address, count, device_id))
            if self.fail_read:
                return Response(error=True)
            if self.short_read:
                return Response(bits=[])
            return Response(bits=[self.shields.get(address, False)])
        return await super().read_coils(address, count=count, device_id=device_id)

    async def write_coils(self, address, *, values, device_id):
        self.calls.append(("write_coils", address, list(values), device_id))
        if not self.ignore_write:
            self.shields[address] = values[0]
        return Response()


class ShieldTests(unittest.IsolatedAsyncioTestCase):
    async def test_individual_address_and_unlock_no_power_command(self):
        client = ShieldClient()
        gateway = g.Gateway(client, 4, True)
        await gateway.write_on_shield(1, True)
        await gateway.write_on_shield(128, True)
        await gateway.write_on_shield(128, False)
        self.assertEqual(client.calls, [
            ("write_coils", 305, [True], 4),
            ("read_coils", 305, 1, 4),
            ("write_coils", 8433, [True], 4),
            ("read_coils", 8433, 1, 4),
            ("write_coils", 8433, [False], 4),
            ("read_coils", 8433, 1, 4),
        ])

    async def test_disabled_and_invalid_inputs_do_not_write(self):
        client = ShieldClient()
        gateway = g.Gateway(client, 1)
        with self.assertRaises(g.GatewayError):
            await gateway.write_on_shield(1, True)
        gateway.write_enabled = True
        for unit, value in ((0, True), (129, True), (True, True), (1, 1)):
            with self.subTest(unit=unit, value=value), self.assertRaises(ValueError):
                await gateway.write_on_shield(unit, value)
        self.assertEqual(client.calls, [])

    async def test_failed_or_short_readback_is_not_confirmed(self):
        for failure in ("fail_read", "short_read", "ignore_write"):
            with self.subTest(failure=failure):
                client = ShieldClient()
                setattr(client, failure, True)
                with self.assertRaises(g.GatewayError):
                    await g.Gateway(client, 1, True).write_on_shield(1, True)
                self.assertEqual(sum(call[0] == "write_coils" for call in client.calls), 1)

    async def test_poll_reports_shield_and_missing_does_not_hide_unit(self):
        client = ShieldClient()
        client.shields[305] = True
        gateway = g.Gateway(client, 1, True)
        data = await gateway.update([1], [])
        self.assertIs(data["indoor"][1]["on_shield"], True)
        client.fail_read = True
        data = await gateway.update([1], [])
        self.assertIn(1, data["indoor"])
        self.assertNotIn("on_shield", data["indoor"][1])
        client.fail_read = False
        client.short_read = True
        data = await gateway.update([1], [])
        self.assertNotIn("on_shield", data["indoor"][1])
