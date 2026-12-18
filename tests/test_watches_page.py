import json
import unittest
from datetime import timedelta

from tests.helpers import core, fresh_data, write

from house_help import page, state, tracker


class WatchesTest(unittest.TestCase):
    def setUp(self):
        self.d = fresh_data()
        self.day = (core.now().date() + timedelta(days=2)).isoformat()

    def slots(self, pronto_price=209, snabbit_price=149, pronto_times=("15:00",), snabbit_times=()):
        write(self.d, "slots.json", {"days": [{
            "date": self.day, "label": "x",
            "pronto": {"minutes": 60, "times": list(pronto_times), "price": pronto_price},
            "snabbit": {"minutes": 60, "times": list(snabbit_times), "price": snabbit_price}}]})

    def run_watches(self):
        run = tracker.Run("tick")
        run.check_watches()
        return run.alerts

    def test_match_within_cap_books(self):
        self.slots()
        state.watch_add(self.day, "15:00", 60, None, None, None)
        alerts = self.run_watches()
        self.assertEqual(len(alerts), 1)
        self.assertTrue(alerts[0].startswith("WATCH MATCH w1: Pronto"), alerts[0])
        self.assertIn("60 min", alerts[0])

    def test_over_cap_asks(self):
        self.slots(pronto_price=300)
        state.watch_add(self.day, "15:00", 60, None, None, None)
        alerts = self.run_watches()
        self.assertIn("above cap", alerts[0])
        self.assertEqual(len(core.load("approvals.json", [])), 1)

    def test_cap_zero_always_asks(self):
        fresh_data(pronto_price_cap=0, snabbit_price_cap=0)
        self.d = core.DATA
        self.slots()
        state.watch_add(self.day, "15:00", 60, None, None, None)
        self.assertFalse(any(a.startswith("WATCH MATCH") for a in self.run_watches()))

    def test_disabled_app_is_ignored(self):
        fresh_data(pronto=False)
        self.d = core.DATA
        self.slots(snabbit_times=("15:30",))
        state.watch_add(self.day, "15:00", 60, None, None, None)
        alerts = self.run_watches()
        self.assertTrue(alerts[0].startswith("WATCH MATCH w1: Snabbit"), alerts)

    def test_watch_with_its_own_length_uses_that_scan_and_needs_a_max_price(self):
        self.slots()
        s = core.load("slots.json", {})
        s["extra"] = {"snabbit:120": {self.day: {"times": ["15:00"], "price": 298}}}
        write(self.d, "slots.json", s)
        state.watch_add(self.day, "15:00", 0, ["snabbit"], 120, None)
        self.assertIn("above cap", self.run_watches()[0])  # no max price: ask
        self.assertEqual(tracker.Run("tick").watch_lengths(), {("snabbit", 120): {self.day}})
        state.watch_stop("all")
        state.watch_add(self.day, "15:00", 0, ["snabbit"], 120, 300)
        self.assertTrue(self.run_watches()[0].startswith("WATCH MATCH w2: Snabbit"))


    def test_watch_only_scan_keeps_the_full_scan_time(self):
        self.slots()
        before = core.load("slots.json", {}).get("scanned_at")
        run = tracker.Run("tick")
        run.save_slots("pronto", 60, [{"date": self.day, "times": ["16:00"], "price": 209}], touch_scan_time=False)
        s = core.load("slots.json", {})
        self.assertEqual(s.get("scanned_at"), before)
        self.assertIn("watch_scanned_at", s)
        self.assertEqual(s["days"][0]["pronto"]["times"], ["16:00"])


class PageTest(unittest.TestCase):
    def test_page_is_self_contained_and_shows_setup(self):
        fresh_data(snabbit=False, pronto_length="60")
        write(core.DATA, "wallets.json", {"pronto": {"balance": 400}, "snabbit": {"balance": 90}})
        write(core.DATA, "bookings.json", {"p1": {"id": "p1", "app": "pronto", "date": core.now().date().isoformat(),
                                                  "start": "23:59", "minutes": 60, "otp": "1234", "ended": False,
                                                  "status": "Confirmed</script>"}})
        path = page.export()
        html = path.read_text()
        self.assertNotIn("__ICON__", html)
        self.assertNotIn("/*__STATUS__*/", html)
        self.assertNotIn("Confirmed</script>", html)  # data can't close the script tag
        blob = html.split("const S = ", 1)[1].split(";\nconst TZ", 1)[0]
        data = json.loads(blob.replace("<\\/", "</"))
        self.assertEqual(data["setup"]["snabbit"]["enabled"], False)
        self.assertEqual(data["setup"]["pronto"]["minutes"], 60)
        self.assertEqual(list(data["wallets"]), ["pronto"])  # the app that isn't configured is hidden
        self.assertEqual(data["intervals"]["slots_every"], 60)
        self.assertEqual(data["intervals"]["watch_every"], 15)
        self.assertTrue(data["refresh_times"])
        self.assertIn("not configured", html)

    def test_page_off(self):
        fresh_data(page=False)
        self.assertIsNone(page.export())


if __name__ == "__main__":
    unittest.main()