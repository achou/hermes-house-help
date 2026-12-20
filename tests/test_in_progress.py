"""A visit in progress: the app's "Ends at 3:39 PM" is the end time, never a new start time."""
import unittest
from datetime import datetime, timedelta

from tests.helpers import core, fresh_data, write

from house_help import apps, page, state, tracker, trmnl

# Snabbit's booking screen while the helper is working (read 20 Dec 2026).
DETAIL = ("Help | Service Ending Soon | Ends at 3:39 PM | Time Remaining | 09:04 | Extend Service | "
          "Check-out OTP | Share with expert to end service | 3 | 8 | 3 | Booked for someone else? | Share OTP | "
          "End Service | You saved ₹46 on this booking")


class InProgressTest(unittest.TestCase):
    def setUp(self):
        self.d = fresh_data()
        self.day = core.now().date().isoformat()
        self.b = {"id": "snabbit-x", "app": "snabbit", "date": self.day, "start": "15:00", "original_start": "15:00",
                  "minutes": 60, "status": "Upcoming", "otp": "789", "ended": False}
        write(self.d, "bookings.json", {"snabbit-x": self.b})

    def test_ends_at_is_not_read_as_the_start(self):
        f = apps.booking_fields(DETAIL)
        self.assertEqual(f.get("ends"), "15:39")
        self.assertNotIn("start", f)

    def test_tracker_keeps_the_start_and_records_the_end(self):
        run = tracker.Run("tick")
        seen = {"date": self.day, "start": "15:00", "status": "In Progress", **apps.booking_fields(DETAIL)}
        run.compare(run.bookings["snabbit-x"], seen)
        b = run.bookings["snabbit-x"]
        self.assertEqual((b["start"], b["ends"], b["status"]), ("15:00", "15:39", "In Progress"))
        self.assertEqual(core.when_label(b), "ends at 3:39 PM")
        self.assertEqual(core.end_dt(b).strftime("%H:%M"), "15:39")
        self.assertIn("ends at 3:39 PM", core.booking_text(b))

    def test_status_page_and_trmnl_say_ends_at(self):
        self.b.update(status="In Progress", ends="15:39")
        write(self.d, "bookings.json", {"snabbit-x": self.b})
        self.assertIn(", ends at 3:39 PM · 60 min · OTP 789 · In Progress", state.status())
        self.assertEqual(page._public_booking(self.b)["time_label"], "ends at 3:39 PM")
        at = datetime.combine(core.now().date(), datetime.strptime("15:30", "%H:%M").time(), core.TZ)
        v = trmnl._visit(self.b, at)
        self.assertEqual((v["day"], v["time_note"], v["time"], v["clock"], v["ampm"], v["state"]),
                         ("Now", "Ends at", "3:39 PM", "3:39", "PM", "In progress"))

    def test_check_out_otp_read_from_digit_boxes(self):
        f = apps.booking_fields(DETAIL)
        self.assertEqual(f.get("checkout_otp"), "383")
        self.assertNotIn("otp", f)  # the start OTP isn't on this screen; keep the one we have
        self.assertEqual(apps.split_otps("Start OTP | Share with expert | 7 | 8 | 9 | Help"), {"otp": "789"})

    def test_in_progress_shows_the_check_out_otp(self):
        run = tracker.Run("tick")
        seen = {"date": self.day, "start": "15:00", "status": "In Progress", **apps.booking_fields(DETAIL)}
        run.compare(run.bookings["snabbit-x"], seen)
        b = run.bookings["snabbit-x"]
        self.assertEqual((b["otp"], b["checkout_otp"]), ("789", "383"))
        self.assertEqual(core.current_otp(b), ("End OTP", "383"))
        write(self.d, "bookings.json", {"snabbit-x": b})
        self.assertIn("· End OTP 383 · In Progress", state.status())
        pb = page._public_booking(b)
        self.assertEqual((pb["otp_label"], pb["otp"]), ("End OTP", "383"))
        v = trmnl._visit(b, core.now())
        self.assertEqual((v["otp_label"], v["otp"]), ("End OTP", "383"))

    def test_before_the_visit_the_start_otp_shows(self):
        self.b["checkout_otp"] = "383"
        self.assertEqual(core.current_otp(self.b), ("OTP", "789"))
        v = trmnl._visit(self.b, core.now())
        self.assertEqual((v["time_note"], v["time"], v["otp_label"], v["otp"]), ("Starts at", "3:00 PM", "OTP", "789"))
        self.assertTrue(v["state"].startswith("Next · "), v["state"])
        self.assertEqual(v["detail"], "Snabbit · 60 min")

    def test_not_started_yet_still_shows_the_start(self):
        self.assertEqual(core.when_label(self.b), "3:00 PM")
        self.b["ends"] = "15:39"  # a stale end time is ignored unless the visit is in progress
        self.assertEqual(core.when_label(self.b), "3:00 PM")
        self.assertEqual(core.end_dt(self.b), core.start_dt(self.b) + timedelta(minutes=60))


if __name__ == "__main__":
    unittest.main()
