"""What the scheduled check does at each tick: bookings first, no phone when there's nothing to do."""
import unittest
from datetime import datetime, timedelta
from unittest import mock

from tests.helpers import core, fresh_data, write

from house_help import tracker


def at(h, m):
    return datetime(2026, 12, 20, h, m, tzinfo=core.TZ)


class TickTest(unittest.TestCase):
    def setUp(self):
        fresh_data()
        tracker.CURRENT.update(full=False, worked=False, fetched=False)
        self.calls = []
        self.patches = [
            mock.patch.object(tracker, "phone_ready", side_effect=lambda mode: self.calls.append("phone_ready") or True),
            mock.patch.object(tracker, "run_status", side_effect=lambda mode, visits, only=None, wallets=True: self.calls.append(
                ("status", only, [b["app"] for b in visits]) + (() if wallets else ("no-wallets",)))),
            mock.patch.object(tracker, "run_slots", side_effect=lambda mode, only=None: self.calls.append(
                "slots" if only is None else ("watch-slots", {a: sorted(d) for a, d in only.items()}))),
            mock.patch.object(tracker, "start_fetch", side_effect=lambda mode: self.calls.append("fetch")),
            mock.patch("signal.alarm"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def tick_at(self, when):
        with mock.patch.object(tracker, "now", return_value=when), mock.patch.object(core, "now", return_value=when):
            tracker.run_tick()

    def booking(self, app, start_at, minutes=60):
        write(core.DATA, "bookings.json", {"b1": {"id": "b1", "app": app, "date": start_at.date().isoformat(),
                                                  "start": start_at.strftime("%H:%M"), "minutes": minutes, "ended": False}})

    def test_bookings_tick_without_a_tracked_booking_never_touches_the_phone(self):
        self.tick_at(at(10, 15))
        self.assertEqual(self.calls, [])

    def test_bookings_tick_reads_only_the_tracked_bookings_app(self):
        self.booking("snabbit", at(11, 0))
        self.tick_at(at(10, 15))
        self.assertEqual(self.calls, ["fetch", "phone_ready", ("status", ["snabbit"], ["snabbit"])])

    def test_booking_outside_its_window_is_left_alone(self):
        self.booking("snabbit", at(12, 0))  # starts in 105 min; tracking starts 60 min before
        self.tick_at(at(10, 15))
        self.assertEqual(self.calls, [])

    def test_slot_tick_reads_the_tracked_booking_first_then_slots(self):
        self.booking("pronto", at(10, 30), 30)
        self.tick_at(at(10, 0))
        self.assertEqual(self.calls, ["fetch", "phone_ready", ("status", None, ["pronto"]), "slots"])

    def test_booking_of_an_app_that_isnt_configured_is_ignored(self):
        fresh_data(pronto=False)
        self.booking("pronto", at(10, 30), 30)
        self.tick_at(at(10, 15))
        self.assertEqual(self.calls, [])

    def watch(self, day, apps=None, length=None):
        w = {"id": "w1", "date": day, "time": "11:00", "window": 60, "apps": apps or ["pronto", "snabbit"], "active": True}
        if length:
            w["length"] = length
        write(core.DATA, "watches.json", [w])

    def test_outside_slot_hours_nothing_runs_by_default_even_with_a_watch(self):
        fresh_data(slots_from=7, slots_until=23)
        self.watch("2026-12-21")
        self.tick_at(at(2, 0))
        self.assertEqual(self.calls, [])

    def test_pending_watch_is_checked_outside_slot_hours_when_the_option_is_on(self):
        fresh_data(slots_from=7, slots_until=23, watch_outside_slot_hours=True)
        self.watch("2026-12-21", apps=["snabbit"])
        self.tick_at(at(2, 0))
        self.assertEqual(self.calls, ["fetch", "phone_ready", ("status", None, [], "no-wallets"),
                                      ("watch-slots", {"snabbit": ["2026-12-21"]})])

    def test_option_on_but_no_watch_still_respects_slot_hours(self):
        fresh_data(slots_from=7, slots_until=23, watch_outside_slot_hours=True)
        self.tick_at(at(2, 0))
        self.assertEqual(self.calls, [])

    def test_watch_outside_hours_keeps_the_watch_every_rhythm(self):
        fresh_data(slots_from=7, slots_until=23, watch_outside_slot_hours=True, watch_every="30")
        self.watch("2026-12-21")
        self.tick_at(at(2, 15))  # a bookings tick, not a watch tick
        self.assertEqual(self.calls, [])

    def test_watch_ticks_between_slot_refreshes(self):
        self.watch("2026-12-21", apps=["pronto"])
        self.tick_at(at(10, 15))  # slots every 60, watches every 15
        self.assertEqual(self.calls, ["fetch", "phone_ready", ("status", None, [], "no-wallets"),
                                      ("watch-slots", {"pronto": ["2026-12-21"]})])

    def test_watch_for_another_length_doesnt_read_the_usual_length(self):
        self.watch("2026-12-21", length=120)  # usual length is 60 on both apps
        self.tick_at(at(10, 15))
        self.assertEqual(self.calls[-1], ("watch-slots", {}))  # only the 2 hr read (inside run_slots)
        self.assertEqual(tracker.Run("tick").watch_lengths(),
                         {("pronto", 120): {"2026-12-21"}, ("snabbit", 120): {"2026-12-21"}})

    def test_full_refresh_reads_wallets(self):
        self.tick_at(at(11, 0))
        self.assertEqual(self.calls[2], ("status", None, []))

    def test_full_refresh_on_the_hour_covers_watches_too(self):
        self.watch("2026-12-21")
        self.tick_at(at(11, 0))
        self.assertEqual(self.calls[-1], "slots")

    def test_mid_refresh_reread_follows_bookings_every(self):
        self.booking("pronto", at(10, 30), 30)
        last = at(10, 1)
        write(core.DATA, "tracker.json", {"last_visit_read_at": last.isoformat()})
        with mock.patch.object(tracker, "now", return_value=last + timedelta(minutes=10)), \
                mock.patch.object(core, "now", return_value=last + timedelta(minutes=10)):
            self.assertFalse(tracker.visit_read_due())
        with mock.patch.object(tracker, "now", return_value=last + timedelta(minutes=14)), \
                mock.patch.object(core, "now", return_value=last + timedelta(minutes=14)):
            self.assertTrue(tracker.visit_read_due())


if __name__ == "__main__":
    unittest.main()