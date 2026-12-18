import unittest
from datetime import datetime

from tests.helpers import core, fresh_data


def at(h, m):
    return datetime(2026, 12, 20, h, m, tzinfo=core.TZ)


class ScheduleTest(unittest.TestCase):
    def test_ticks(self):
        fresh_data(slots_every="30")
        self.assertTrue(core.is_slot_time(at(10, 0)))
        self.assertTrue(core.is_slot_time(at(10, 31)))   # a check can start a minute late
        self.assertFalse(core.is_slot_time(at(10, 15)))
        self.assertTrue(core.is_bookings_time(at(10, 15)))
        self.assertTrue(core.is_bookings_time(at(10, 45)))

    def test_slot_hours_window_including_overnight(self):
        fresh_data(slots_from=7, slots_until=23)
        self.assertFalse(core.is_slot_time(at(3, 0)))
        self.assertTrue(core.is_slot_time(at(7, 0)))
        self.assertFalse(core.is_slot_time(at(23, 0)))
        self.assertTrue(core.is_bookings_time(at(3, 0)))  # bookings are checked at any hour
        fresh_data(slots_from=22, slots_until=6)
        self.assertTrue(core.is_slot_time(at(2, 0)))
        self.assertFalse(core.is_slot_time(at(12, 0)))

    def test_next_refreshes_skip_quiet_hours(self):
        fresh_data(slots_every="60", slots_from=7, slots_until=23)
        nxt = core.next_slot_refreshes(at(22, 10), 2)
        self.assertEqual([(t.day, t.hour) for t in nxt], [(21, 7), (21, 8)])

    def test_tracking_window(self):
        fresh_data(track_before_start=30, track_after_end=60)
        b = {"date": "2026-12-20", "start": "15:00", "minutes": 60}
        self.assertFalse(core.in_visit_window(b, at(14, 29)))
        self.assertTrue(core.in_visit_window(b, at(14, 30)))
        self.assertTrue(core.in_visit_window(b, at(17, 0)))
        self.assertFalse(core.in_visit_window(b, at(17, 1)))


if __name__ == "__main__":
    unittest.main()