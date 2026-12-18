"""A watch for one named app never books the other app, and its terms say which apps it covers."""
import unittest
from datetime import timedelta

from tests.helpers import core, fresh_data, write

from house_help import state, tracker


class WatchAppsTest(unittest.TestCase):
    def setUp(self):
        self.d = fresh_data()
        self.day = (core.now().date() + timedelta(days=2)).isoformat()
        # Pronto 4 PM full; Snabbit 4 PM open within the cap
        write(self.d, "slots.json", {"days": [{
            "date": self.day, "label": "x",
            "pronto": {"minutes": 60, "times": ["08:30"], "price": 209},
            "snabbit": {"minutes": 60, "times": ["16:00"], "price": 129}}]})

    def run_watches(self):
        run = tracker.Run("tick")
        run.check_watches()
        return run.alerts

    def test_pronto_only_watch_never_books_snabbit(self):
        out = state.watch_add(self.day, "16:00", 0, ["pronto"], None, None)
        self.assertIn("Pronto only", out)
        self.assertIn("exactly", out)
        self.assertEqual(core.load("watches.json", [])[0]["apps"], ["pronto"])
        alerts = self.run_watches()
        self.assertFalse(any(a.startswith("WATCH MATCH") for a in alerts), alerts)
        self.assertFalse(any("Snabbit" in a for a in alerts), alerts)

    def test_no_app_named_covers_both_and_says_so(self):
        out = state.watch_add(self.day, "16:00", 0, None, None, None)
        self.assertIn("Pronto or Snabbit", out)
        alerts = self.run_watches()
        self.assertTrue(alerts[0].startswith("WATCH MATCH w1: Snabbit"), alerts)

    def test_terms_show_the_price_it_books_at(self):
        out = state.watch_add(self.day, "16:00", 0, ["pronto"], None, None)
        self.assertIn(f"books on its own up to ₹{core.ST['pronto_price_cap']}", out)
        state.watch_stop("all")
        # a length other than the setting with no max price: it asks
        out = state.watch_add(self.day, "16:00", 0, ["snabbit"], 120, None)
        self.assertIn("no price limit set, so it asks before booking", out)
        state.watch_stop("all")
        out = state.watch_add(self.day, "16:00", 0, ["pronto"], 60, 220)
        self.assertIn("books on its own up to ₹220", out)

    def test_hours_note_only_when_slot_hours_limit_the_watch(self):
        out = state.watch_add(self.day, "16:00", 0, ["pronto"], None, None)
        self.assertNotIn("checked only", out)  # 0-24 (the default): around the clock
        state.watch_stop("all")
        core.ST.update(slots_from=7, slots_until=23)
        out = state.watch_add(self.day, "16:00", 0, ["pronto"], None, None)
        self.assertTrue(out.endswith(" · checked only 7 AM–11 PM"), out)
        state.watch_stop("all")
        core.ST.update(slots_from=22, slots_until=6)
        self.assertIn("checked only 10 PM–6 AM", state.watch_add(self.day, "16:00", 0, ["pronto"], None, None))
        state.watch_stop("all")
        core.ST["watch_outside_slot_hours"] = True
        self.assertNotIn("checked only", state.watch_add(self.day, "16:00", 0, ["pronto"], None, None))


if __name__ == "__main__":
    unittest.main()
