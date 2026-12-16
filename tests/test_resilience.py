"""Offline tests for the rescan schedule and the failure breaker."""
import unittest

from test_gateway import Client, Response, g, p


class RescanScheduleTests(unittest.TestCase):
    def test_first_cycle_does_not_rescan_after_setup_scan(self):
        self.assertFalse(p.should_rescan(0))

    def test_rescans_every_n_cycles(self):
        self.assertEqual([c for c in range(31) if p.should_rescan(c)], [10, 20, 30])
        self.assertEqual([c for c in range(7) if p.should_rescan(c, 3)], [3, 6])


class ProbeDelayTests(unittest.TestCase):
    def test_schedule_grows_then_repeats_hourly(self):
        self.assertEqual([p.probe_delay(n) for n in range(7)],
                         [300, 900, 1800, 3600, 3600, 3600, 3600])

    def test_negative_attempt_rejected(self):
        with self.assertRaises(ValueError):
            p.probe_delay(-1)


class GatewayProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_probe_true_when_gateway_answers(self):
        client = Client()
        gw = g.Gateway(lambda: client, 1)
        self.assertTrue(await gw.probe())
        self.assertEqual(client.calls, [("read_coils", 88, 1, 1)])

    async def test_probe_true_on_exception_response(self):
        class Refusing(Client):
            async def read_coils(self, address, *, count, device_id):
                return Response(error=True)

        gw = g.Gateway(lambda: Refusing(), 1)
        self.assertTrue(await gw.probe())

    async def test_probe_false_on_transport_failure(self):
        class Dead(Client):
            connected = False

            async def connect(self):
                return False

        gw = g.Gateway(lambda: Dead(), 1)
        self.assertFalse(await gw.probe())


class FailureBreakerTests(unittest.TestCase):
    def test_trips_once_and_needs_reset(self):
        breaker = p.FailureBreaker(limit=3)
        self.assertEqual([breaker.record_failure() for _ in range(2)], [False, False])
        self.assertFalse(breaker.tripped)
        self.assertTrue(breaker.record_failure())
        self.assertTrue(breaker.tripped)
        self.assertFalse(breaker.record_failure())
        breaker.record_success()
        self.assertTrue(breaker.tripped)
        breaker.reset()
        self.assertFalse(breaker.tripped)
        self.assertEqual(breaker.failures, 0)

    def test_success_resets_counter(self):
        breaker = p.FailureBreaker(limit=3)
        breaker.record_failure()
        breaker.record_failure()
        breaker.record_success()
        self.assertEqual(breaker.failures, 0)
        breaker.record_failure()
        breaker.record_failure()
        self.assertFalse(breaker.tripped)

    def test_invalid_limit(self):
        with self.assertRaises(ValueError):
            p.FailureBreaker(limit=0)

    def test_default_limit(self):
        self.assertEqual(p.FailureBreaker().limit, p.FAILURE_LIMIT)


if __name__ == "__main__":
    unittest.main()
