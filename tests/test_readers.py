import unittest
from datetime import date
from unittest import mock

from tests.helpers import core, fresh_data

from house_help import apps


def node(label, cls="Button", x=100, y=500, click=True, enabled=True, selected=False):
    return {"label": label, "cls": cls, "x": x, "y": y, "click": click, "enabled": enabled, "selected": selected}


class ParsersTest(unittest.TestCase):
    def setUp(self):
        fresh_data()

    def test_clock_and_day(self):
        self.assertEqual(core.parse_clock("3:00 pm"), "15:00")
        self.assertEqual(core.parse_clock("12:30 AM"), "00:30")
        self.assertEqual(core.parse_clock("11 AM"), "11:00")
        today = date(2026, 12, 16)  # a Wednesday
        self.assertEqual(core.parse_day("Tomorrow", today), date(2026, 12, 17))
        self.assertEqual(core.parse_day("Sat", today), date(2026, 12, 19))
        self.assertEqual(core.parse_day("2 Jan", today), date(2027, 1, 2))

    def test_booking_fields(self):
        f = apps.booking_fields("Sat 19 Dec | 3:00 pm | Hourly Service 0.5 hr | OTP 4821")
        self.assertEqual((f["start"], f["minutes"], f["otp"]), ("15:00", 30, "4821"))
        self.assertEqual(apps.booking_fields("2 hrs | 11:00 AM")["minutes"], 120)

    def test_length_labels_dont_confuse_similar_lengths(self):
        self.assertTrue(apps.label_is("1 hr, ₹209, ₹250", "1 hr"))
        self.assertFalse(apps.label_is("1.5 hr, ₹314, ₹375", "1 hr"))
        self.assertTrue(apps.label_is("2 hrs | ₹298 | ₹499", "2 hrs"))
        self.assertFalse(apps.label_is("2.5 hrs | ₹370", "2 hrs"))
        self.assertEqual(apps.prices_after("60 min | ₹149 | ₹199", "60 min"), [149.0, 199.0])
        self.assertEqual(core.length_label("pronto", 90), "1.5 hr")
        self.assertIsNone(core.length_label("snabbit", 30))

    def test_screen_regions_scale_with_the_phone(self):
        chip = node("₹500", y=250)
        core.save("device.json", {"width": 720, "height": 1650})
        self.assertEqual(apps.top_chips([chip]), [])          # 250 is below a 720x1650 top bar
        core.save("device.json", {"width": 1080, "height": 2400})
        self.assertEqual(apps.top_chips([chip]), [chip])      # but inside a 1080x2400 one

    def test_snabbit_bookings_card(self):
        nodes = [node("Tomorrow, 01:45 PM | 60 min x 1 visit | House Help | Confirmed", y=400),
                 node("My Bookings", y=1464)]
        with mock.patch.object(apps, "screen", return_value=nodes), \
                mock.patch.object(apps, "settle", return_value=nodes), \
                mock.patch.object(apps, "tap"):
            out = apps.Snabbit().bookings()
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["start"], out[0]["minutes"], out[0]["status"]), ("13:45", 60, "Confirmed"))

    def test_snabbit_reads_the_chosen_length_only(self):
        day = [node("60 min | ₹149 | ₹199"), node("2 hrs | ₹298 | ₹499", x=540)]
        grid = [node("3:00 PM"), node("3:15 PM | Sold Out", enabled=False), node("4:00 PM")]
        tapped = []
        with mock.patch.object(apps, "screen", return_value=grid), \
                mock.patch.object(apps, "tap", side_effect=lambda x, y, wait=0: tapped.append(x)), \
                mock.patch.object(apps, "swipe"):
            res = apps.Snabbit()._times_for_day(day, "2 hrs")
        self.assertEqual(tapped[0], 540)
        self.assertEqual(res["times"], ["15:00", "16:00"])
        self.assertEqual((res["price"], res["list_price"]), (298.0, 499.0))

    def test_rating_sheet_uses_the_apps_setting(self):
        fresh_data(snabbit_rating="4")
        sheet = [node("Rate your experience", click=False), node("Skip", x=600, y=1300)]
        after = [node("Submit", x=360, y=1473)]
        taps = []
        with mock.patch.object(apps.phone, "focus", return_value="com.snabbit.customer/.Main"), \
                mock.patch.object(apps, "screen", side_effect=[after, []]), \
                mock.patch.object(apps, "tap", side_effect=lambda x, y, wait=0: taps.append((x, y))):
            self.assertTrue(apps.handle_rating(sheet))
        self.assertEqual(taps[0], (462, 1421))  # 4th star
        self.assertEqual(taps[1], (360, 1473))  # Submit

    def test_rating_skip(self):
        fresh_data(pronto_rating="skip")
        sheet = [node("Rate your experience", click=False), node("Skip", x=600, y=1300)]
        taps = []
        with mock.patch.object(apps.phone, "focus", return_value="com.company.pronto/.Main"), \
                mock.patch.object(apps, "tap", side_effect=lambda x, y, wait=0: taps.append((x, y))):
            self.assertTrue(apps.handle_rating(sheet))
        self.assertEqual(taps, [(600, 1300)])


if __name__ == "__main__":
    unittest.main()
