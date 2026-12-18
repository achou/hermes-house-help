"""Watches on a day that has (or gets) another visit."""
import unittest
from datetime import timedelta

from tests.helpers import core, fresh_data, write

from house_help import state, tracker


class SecondVisitWatchTest(unittest.TestCase):
    def setUp(self):
        self.d = fresh_data()
        self.day = (core.now().date() + timedelta(days=2)).isoformat()
        self.bookings = {}

    def book(self, bid, start, app="pronto"):
        self.bookings[bid] = {"id": bid, "app": app, "date": self.day, "start": start, "minutes": 60, "ended": False}
        write(self.d, "bookings.json", self.bookings)

    def evening_open(self, times=("18:00",)):
        write(self.d, "slots.json", {"days": [{"date": self.day, "label": "x",
                                               "pronto": {"minutes": 60, "times": list(times), "price": 209}}]})

    def check(self):
        run = tracker.Run("tick")
        run.check_watches()
        return run.alerts, {w["id"]: w for w in core.load("watches.json", [])}

    def test_morning_booking_doesnt_close_an_evening_watch(self):
        self.book("b-am", "09:00")
        out = state.watch_add(self.day, "18:00", 60, None, None, None)
        self.assertIn("second visit", out)
        self.evening_open()
        alerts, ws = self.check()
        self.assertTrue(ws["w1"]["active"])
        self.assertTrue(alerts[0].startswith("WATCH MATCH w1: Pronto"), alerts)

    def test_booking_inside_the_window_tells_the_user_then_closes(self):
        state.watch_add(self.day, "18:00", 60, None, None, None)
        self.book("b-pm", "18:30")
        alerts, ws = self.check()
        self.assertFalse(ws["w1"]["active"])
        self.assertEqual(len(alerts), 1)
        self.assertTrue(alerts[0].startswith("Stopped watching"), alerts)
        self.assertIn("6:30 PM", alerts[0])

    def test_new_booking_outside_the_window_pauses_and_asks_once(self):
        state.watch_add(self.day, "18:00", 60, None, None, None)
        self.book("b-pm2", "14:00")
        self.evening_open()
        alerts, ws = self.check()
        self.assertTrue(ws["w1"]["active"])
        self.assertTrue(ws["w1"]["hold"])
        self.assertEqual(len(alerts), 1)
        self.assertIn("Still want a visit around 6:00 PM", alerts[0])
        self.assertFalse(any(a.startswith("WATCH MATCH") for a in alerts))  # no booking while paused
        self.assertEqual([a["kind"] for a in core.load("approvals.json", [])], ["watch-second"])
        alerts, _ = self.check()
        self.assertEqual(alerts, [])  # asked once

    def test_keep_resumes_and_books(self):
        state.watch_add(self.day, "18:00", 60, None, None, None)
        self.book("b-pm2", "14:00")
        self.evening_open()
        self.check()
        self.assertEqual(state.watch_keep("w1"), "Kept 1")
        self.assertEqual(core.load("approvals.json", []), [])
        alerts, ws = self.check()
        self.assertNotIn("hold", ws["w1"])
        self.assertTrue(alerts[0].startswith("WATCH MATCH w1"), alerts)

    def test_stop_ends_a_paused_watch(self):
        state.watch_add(self.day, "18:00", 60, None, None, None)
        self.book("b-pm2", "14:00")
        self.check()
        self.assertEqual(state.watch_stop("w1"), "Stopped 1")
        self.assertEqual(core.load("approvals.json", []), [])

    def test_if_the_other_visit_goes_away_the_watch_carries_on(self):
        state.watch_add(self.day, "18:00", 60, None, None, None)
        self.book("b-pm2", "14:00")
        self.check()
        self.bookings["b-pm2"]["ended"] = True
        write(self.d, "bookings.json", self.bookings)
        self.evening_open()
        alerts, ws = self.check()
        self.assertNotIn("hold", ws["w1"])
        self.assertTrue(alerts[0].startswith("WATCH MATCH"), alerts)

    def test_question_off_keeps_watching(self):
        fresh_data(ask_before_second_visit=False)
        self.d = core.DATA
        state.watch_add(self.day, "18:00", 60, None, None, None)
        self.book("b-pm2", "14:00")
        self.evening_open()
        alerts, ws = self.check()
        self.assertNotIn("hold", ws["w1"])
        self.assertTrue(alerts[0].startswith("WATCH MATCH"), alerts)

    def test_two_watches_a_day_unless_they_overlap(self):
        self.assertTrue(state.watch_add(self.day, "09:00", 60, None, None, None).startswith("Added w1: "))
        self.assertTrue(state.watch_add(self.day, "18:00", 60, None, None, None).startswith("Added w2: "))
        self.assertTrue(state.watch_add(self.day, "10:30", 60, None, None, None).startswith("ALREADY WATCHING w1"))

    def test_watch_on_a_window_that_is_already_booked_is_refused(self):
        self.book("b-pm", "18:00")
        self.assertTrue(state.watch_add(self.day, "18:30", 60, None, None, None).startswith("ALREADY BOOKED"))

    def test_old_watch_without_existing_treats_current_bookings_as_known(self):
        self.book("b-am", "09:00")
        write(self.d, "watches.json", [{"id": "w1", "date": self.day, "time": "18:00", "window": 60,
                                        "apps": ["pronto", "snabbit"], "active": True}])
        self.evening_open()
        alerts, ws = self.check()
        self.assertTrue(ws["w1"]["active"])
        self.assertTrue(alerts[0].startswith("WATCH MATCH"), alerts)


if __name__ == "__main__":
    unittest.main()