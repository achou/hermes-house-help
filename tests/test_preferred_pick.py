"""\"book <day>\" with no time: the default pick from preferred_slots."""
import unittest
from datetime import timedelta

from tests.helpers import core, fresh_data, write

from house_help import state


class PreferredPickTest(unittest.TestCase):
    def setUp(self):
        self.d = fresh_data()
        self.day = (core.now().date() + timedelta(days=2)).isoformat()

    def slots(self, pronto, snabbit):
        write(self.d, "slots.json", {"scanned_at": core.iso(core.now()), "days": [{
            "date": self.day, "label": "Mon 21 Dec",
            "pronto": {"minutes": 30, "times": pronto, "price": 115},
            "snabbit": {"minutes": 60, "times": snabbit, "price": 129}}]})

    def pick(self, window="14:00-15:00", first="pronto"):
        core.ST["preferred_slots"], core.ST["first_choice"] = window, first
        return state.preferred_pick(core.load("slots.json", {})["days"][0])

    def test_first_choice_app_wins_inside_the_window(self):
        self.slots(["14:30", "16:00"], ["14:00", "14:15"])
        self.assertEqual(self.pick(), ("pronto", "14:30"))
        self.assertEqual(self.pick(first="snabbit"), ("snabbit", "14:00"))

    def test_other_app_when_first_choice_has_nothing_in_the_window(self):
        self.slots(["09:00", "15:00"], ["14:45", "17:00"])
        self.assertEqual(self.pick(), ("snabbit", "14:45"))

    def test_window_end_is_exclusive_and_empty_window_gives_none(self):
        self.slots(["15:00"], ["13:45", "15:00"])
        self.assertIsNone(self.pick())
        self.assertIn("default pick (2:00 PM–3:00 PM): none open in that window", state.slots(self.day))

    def test_no_preferred_slots_means_no_pick_line(self):
        self.slots(["14:30"], [])
        core.ST["preferred_slots"] = ""
        self.assertIsNone(state.preferred_pick(core.load("slots.json", {})["days"][0]))
        self.assertNotIn("default pick", state.slots(self.day))

    def test_named_app_only_never_falls_back_to_the_other_app_or_outside_the_window(self):
        # "book Pronto for Monday": Pronto has only 8:30 AM, Snabbit has 2:00 PM
        self.slots(["08:30"], ["14:00"])
        core.ST["preferred_slots"] = "14:00-15:00"
        d = core.load("slots.json", {})["days"][0]
        self.assertIsNone(state.preferred_pick(d, "pronto"))
        self.assertEqual(state.preferred_pick(d, "snabbit"), ("snabbit", "14:00"))
        self.assertIn("default pick (2:00 PM–3:00 PM, Pronto only): none open in that window",
                      state.slots(self.day, "pronto"))

    def test_named_app_picks_its_own_earliest_in_the_window(self):
        self.slots(["14:30"], ["14:00"])
        core.ST["preferred_slots"] = "14:00-15:00"
        self.assertIn("default pick (2:00 PM–3:00 PM, Pronto only): Pronto 2:30 PM", state.slots(self.day, "pronto"))

    def test_slots_output_names_the_pick(self):
        self.slots([], ["14:15", "14:30"])
        core.ST["preferred_slots"] = "14:00-15:00"
        self.assertIn("Mon 21 Dec · default pick (2:00 PM–3:00 PM): Snabbit 2:15 PM", state.slots(self.day))


if __name__ == "__main__":
    unittest.main()
