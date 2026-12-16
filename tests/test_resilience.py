"""Offline tests for the rescan schedule and the failure breaker."""
import unittest

from test_gateway import p


class RescanScheduleTests(unittest.TestCase):
    def test_first_cycle_does_not_rescan_after_setup_scan(self):
        self.assertFalse(p.should_rescan(0))

    def test_rescans_every_n_cycles(self):
        self.assertEqual([c for c in range(31) if p.should_rescan(c)], [10, 20, 30])
        self.assertEqual([c for c in range(7) if p.should_rescan(c, 3)], [3, 6])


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
