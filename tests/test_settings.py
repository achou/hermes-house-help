import re
import unittest

from tests.helpers import ROOT, S


class SettingsTest(unittest.TestCase):
    def test_manifest_lists_every_setting_with_the_same_default(self):
        text = (ROOT / "plugin.yaml").read_text()
        block = text.split("config_schema:", 1)[1]
        keys = re.findall(r"^  (\w+): \{", block, re.M)
        self.assertEqual(keys, list(S.SCHEMA))
        for key, (typ, default, choices, _label, _desc) in S.SCHEMA.items():
            line = re.search(rf"^  {key}: (.*)$", block, re.M).group(1)
            self.assertIn(f"type: {typ}", line)
            want = ("true" if default else "false") if isinstance(default, bool) else (
                str(default) if isinstance(default, int) else f'"{default}"')
            self.assertIn(f"default: {want}", line, key)

    def test_defaults(self):
        d = S.defaults()
        self.assertEqual((d["pronto_length"], d["snabbit_length"]), ("60", "60"))
        self.assertEqual((d["slots_every"], d["bookings_every"], d["watch_every"]), ("60", "15", "15"))
        self.assertEqual((d["track_before_start"], d["track_after_end"]), (60, 180))
        self.assertEqual((d["pronto_rating"], d["snabbit_rating"]), ("5", "5"))
        self.assertEqual((d["pronto_price_cap"], d["snabbit_price_cap"], d["wallet_alert"]), (250, 250, 500))
        self.assertIs(d["watch_outside_slot_hours"], False)

    def test_coerce_checks_choices_types_and_ranges(self):
        self.assertEqual(S.coerce("pronto_length", 120), "120")
        self.assertEqual(S.coerce("pronto", "off"), False)
        self.assertEqual(S.coerce("wallet_alert", "₹1,500"), 1500)
        for key, bad in [("pronto_length", "150"), ("snabbit_length", "30"), ("slots_from", 24),
                         ("timezone", "Mars/Base"), ("preferred_slots", "2pm"), ("nope", 1),
                         ("pronto_rating", "6")]:
            with self.assertRaises(S.SettingError, msg=key):
                S.coerce(key, bad)

    def test_bad_saved_value_falls_back_and_is_reported(self):
        vals = S.effective(lambda k: {"pronto_length": "45"}.get(k))
        self.assertEqual(vals["pronto_length"], S.SCHEMA["pronto_length"][1])
        self.assertTrue(any("pronto_length" in p for p in vals["_problems"]))

    def test_tick_interval_and_cron(self):
        self.assertEqual(S.tick_every({"slots_every": "30", "bookings_every": "15"}), 15)
        self.assertEqual(S.tick_every({"slots_every": "30", "bookings_every": "20", "watch_every": "30"}), 10)
        self.assertEqual(S.tick_every({"slots_every": "60", "bookings_every": "30", "watch_every": "20"}), 10)
        self.assertEqual(S.cron_schedule({"slots_every": "60", "bookings_every": "60", "watch_every": "60"}), "0 * * * *")
        self.assertEqual(S.cron_schedule(S.defaults()), "*/15 * * * *")
        self.assertEqual(S.cron_schedule({"slots_every": "120", "bookings_every": "15"}), "*/15 * * * *")

    def test_apps_enabled_puts_first_choice_first(self):
        self.assertEqual(S.apps_enabled({"pronto": True, "snabbit": True, "first_choice": "snabbit"}),
                         ["snabbit", "pronto"])
        self.assertEqual(S.apps_enabled({"pronto": False, "snabbit": True, "first_choice": "pronto"}), ["snabbit"])


if __name__ == "__main__":
    unittest.main()