"""Setting the computer's clock back extends no approval and revives no marker."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from agent_desktop import core
from agent_desktop.worker import TAKE_MARKER_SECONDS, TAKE_REQUESTED, Worker

HOUR = 3600


class ClockTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="desktop-clock-")
        self.addCleanup(temporary.cleanup)
        self.runtime = Path(temporary.name)
        self.worker = Worker.__new__(Worker)
        self.worker.stop = False
        self.worker.info = {"mode": "host", "runtime": str(self.runtime)}

    def later(self, seconds, clock=0):
        """`seconds` pass, and someone also moves the wall clock by `clock`."""
        wall, up = time.time(), time.clock_gettime(time.CLOCK_BOOTTIME)
        stack = mock.patch.multiple(
            time,
            time=lambda: wall + seconds + clock,
            clock_gettime=lambda _: up + seconds,
        )
        stack.start()
        self.addCleanup(stack.stop)

    def approve(self, seconds):
        self.worker.info.update(
            expires_at=time.time() + seconds,
            expires_uptime=time.clock_gettime(time.CLOCK_BOOTTIME) + seconds,
        )

    def test_a_host_session_ends_on_time(self):
        self.approve(60)
        self.assertIsNone(self.worker.host_ended())
        self.later(61, clock=-HOUR)
        self.assertEqual(self.worker.host_ended(), "the host session expired")

    def test_a_clock_set_back_ends_nothing_early(self):
        self.approve(60)
        self.later(30, clock=-HOUR)
        self.assertIsNone(self.worker.host_ended())

    def test_a_leftover_take_marker_lapses(self):
        core.leave_marker(self.worker.info, TAKE_REQUESTED)
        self.assertTrue(self.worker.take_requested())
        self.later(TAKE_MARKER_SECONDS + 1, clock=-HOUR)
        self.assertFalse(self.worker.take_requested())

    def test_a_take_counts_across_a_clock_change(self):
        core.leave_marker(self.worker.info, TAKE_REQUESTED)
        self.later(1, clock=-HOUR)
        self.assertTrue(self.worker.take_requested())

    def test_a_marker_without_an_uptime(self):
        # From a client of an earlier version, which leaves an empty file.
        marker = self.runtime / TAKE_REQUESTED
        marker.touch()
        self.assertTrue(self.worker.take_requested())
        ahead = time.time() + HOUR
        os.utime(marker, (ahead, ahead))
        self.assertFalse(self.worker.take_requested())


if __name__ == "__main__":
    unittest.main()
