"""TRMNL screen: display text, the payload, pushing only on change, and the plugin ZIP."""
import json
import re
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from tests.helpers import ROOT, core, fresh_data, write

from house_help import settings as S
from house_help import trmnl

NOW = datetime(2026, 12, 19, 20, 0, tzinfo=core.ZoneInfo("Asia/Kolkata"))


def q(start, end, step=15):
    out, m = [], int(start[:2]) * 60 + int(start[3:])
    while m <= int(end[:2]) * 60 + int(end[3:]):
        out.append(f"{m // 60:02d}:{m % 60:02d}")
        m += step
    return out


class Resp:
    def __init__(self, status=200):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TextTest(unittest.TestCase):
    def test_few_times_are_listed(self):
        self.assertEqual(trmnl.slots_text(["13:00", "13:30", "15:00", "15:30"]), "1, 1:30, 3, 3:30 PM")
        self.assertEqual(trmnl.slots_text(["09:30", "10:00", "13:00"]), "9:30, 10 AM, 1 PM")

    def test_runs_become_spans_with_am_pm_once_and_long_days_become_parts_of_day(self):
        self.assertEqual(trmnl.slots_text(q("08:15", "09:15") + q("09:45", "19:00")), "8:15–9:15, 9:45 AM–7 PM")
        many = q("08:30", "09:00") + q("10:00", "11:00") + q("13:00", "16:00") + q("17:15", "17:30") + q("18:00", "19:00")
        self.assertEqual(trmnl.slots_text(many), "8:30–9, 10–11 AM, 1–4, 5:15–5:30, 6–7 PM")
        self.assertEqual(trmnl.slots_text(many, chars=38), "8:30–11 AM, 1–4, 5:15–7 PM, some gaps")
        # times two hours apart are separate times, not one range
        self.assertEqual(trmnl.slots_text(["07:00", "09:00", "11:00", "13:00", "15:00", "17:00"]), "7, 9, 11 AM, 1, 3, 5 PM")
        self.assertEqual(trmnl.when_text(many), "all day")
        self.assertEqual(trmnl.slots_text([]), "")
        for times in (many, q("06:00", "21:00", 30), ["07:00", "09:00", "11:00", "13:00", "15:00", "17:00", "19:00"]):
            self.assertLessEqual(len(trmnl.slots_text(times)), trmnl.FULL_CHARS + 6, times)

    def test_the_preferred_pick_is_split_out_for_highlighting(self):
        self.assertEqual(trmnl.slots_line(q("13:00", "16:00"), "14:00"), {"pre": "1–1:45, ", "pick": "2", "post": "–4 PM"})
        self.assertEqual(trmnl.slots_line(["13:00", "13:30", "14:00", "15:30"], "14:00"),
                         {"pre": "1, 1:30, ", "pick": "2", "post": ", 3:30 PM"})
        self.assertEqual(trmnl.slots_line(q("14:00", "16:00"), "14:00"), {"pre": "", "pick": "2", "post": "–4 PM"})
        self.assertEqual(trmnl.slots_line(q("13:00", "16:00"), None)["pick"], "")
        many = q("08:30", "09:00") + q("10:00", "11:00") + q("13:00", "16:00") + q("17:15", "17:30") + q("18:00", "19:00")
        line = trmnl.slots_line(many, "14:00")
        self.assertEqual(line["pick"], "2")
        self.assertLessEqual(len(line["pre"] + line["pick"] + line["post"]), trmnl.FULL_CHARS)

    def test_questions_are_cut_to_one_short_line(self):
        long = "Pronto · Sat 12 Dec, 3:00 PM · 30 min · ₹115 (₹126.02 from Pronto Money, ₹400 before). ⚠ above your ₹100 cap. Book it?"
        self.assertEqual(trmnl.short_need({"text": long}), "Book Pronto Sat 3:00 PM? ₹115")
        self.assertEqual(trmnl.short_need({"text": long, "short": "Pronto Sat 3 PM, ₹115?"}), "Pronto Sat 3 PM, ₹115?")
        other = "Pronto has nothing open Mon 21 Dec, 2–3 PM (Snabbit has 2:00 PM). Which should I book?"
        self.assertEqual(trmnl.short_need({"text": other}), "Pronto has nothing open Mon 21 Dec, 2–3 PM")

    def test_url_is_masked(self):
        self.assertEqual(trmnl.mask("https://trmnl.com/api/custom_plugins/abc-123456"), "…123456")


class PayloadTest(unittest.TestCase):
    def setUp(self):
        self.d = fresh_data(pronto_length="30", snabbit_length="60", pronto_price_cap=150, snabbit_price_cap=150,
                            preferred_slots="14:00-15:00")
        self.patch = mock.patch.object(trmnl, "now", lambda: NOW)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        write(self.d, "slots.json", {"days": [
            {"date": "2026-12-20", "label": "Sun 20 Dec", "pronto": {"times": [], "note": "fully booked"},
             "snabbit": {"times": q("13:00", "16:00"), "price": 149}}]})
        write(self.d, "bookings.json", {"s1": {"id": "s1", "app": "snabbit", "date": "2026-12-20", "start": "15:00",
                                               "minutes": 60, "otp": "789", "status": "Upcoming"}})
        write(self.d, "approvals.json", [{"id": "a1", "text": "Pronto Mon 4:00 PM ₹209 ⚠ above your cap. Book it? (yes/no)"}])
        write(self.d, "watches.json", [{"id": "w1", "date": "2026-12-21", "time": "16:00", "window": 0,
                                        "apps": ["pronto"], "length": 60, "max_price": 300, "active": True,
                                        "status_text": "not open yet"}])
        write(self.d, "wallets.json", {"pronto": {"balance": 525.0}, "snabbit": {"balance": 171.0, "low": True}})

    def test_payload_is_display_ready(self):
        p = trmnl.payload()
        self.assertEqual((p["next"]["day"], p["next"]["time"], p["next"]["otp"]), ("Tomorrow", "3:00 PM", "789"))
        self.assertEqual(p["needs"][0]["text"], "Pronto Mon 4:00 PM ₹209 above your cap")  # first sentence, no ⚠
        self.assertEqual(p["watches"][0]["terms"], "Pronto only · exactly · 60 min · up to ₹300")
        self.assertEqual(p["days"][0]["snabbit"], {"pre": "1–1:45, ", "pick": "2", "post": "–4 PM"})
        self.assertEqual(p["days"][0]["pronto"], {"pre": "Fully booked", "pick": "", "post": ""})
        self.assertEqual(p["days"][0]["visit"], "Visit 3 PM")
        self.assertEqual(p["pick"], {"text": "Snabbit · Sun 2:00 PM", "window": "2–3 PM"})
        self.assertEqual([o["s"] for o in p["open"]], ["Pronto: nothing open", "Snabbit: Sun"])
        self.assertNotIn("changes", p)
        self.assertEqual([w["low"] for w in p["wallets"]], [False, True])

    def test_body_fits_trmnl_limit(self):
        days = [{"date": f"2026-12-{20 + i}", "pronto": {"times": q("06:00", "21:00", 15)},
                 "snabbit": {"times": q("06:00", "21:00", 15)}} for i in range(8)]
        write(self.d, "slots.json", {"days": days})
        self.assertLessEqual(len(trmnl.body()), trmnl.LIMIT)

    def test_push_only_on_change_and_never_twice_within_five_minutes(self):
        S.write_snapshot(self.d, core.ST | {"trmnl_webhook_url": "https://trmnl.com/api/custom_plugins/x"})
        core.init(self.d)
        with mock.patch("urllib.request.urlopen", return_value=Resp(200)) as post:
            self.assertTrue(trmnl.push().startswith("TRMNL: sent"))
            self.assertEqual(trmnl.push(), "TRMNL: no change")
            write(self.d, "approvals.json", [])
            self.assertIn("sends with the next check", trmnl.push())
            self.assertEqual(post.call_count, 1)
            rec = core.load("trmnl.json", {})
            rec["pushed_at"] = core.iso(NOW - timedelta(minutes=6))
            core.save("trmnl.json", rec)
            self.assertTrue(trmnl.push().startswith("TRMNL: sent"))
            self.assertEqual(post.call_count, 2)
            sent = json.loads(post.call_args[0][0].data)
            self.assertEqual(sent["merge_variables"]["needs"], [])

    def test_off_without_url_and_errors_never_raise(self):
        self.assertIn("off", trmnl.push())
        S.write_snapshot(self.d, core.ST | {"trmnl_webhook_url": "https://trmnl.com/api/custom_plugins/x"})
        core.init(self.d)
        with mock.patch("urllib.request.urlopen", side_effect=OSError("no network")):
            self.assertIn("not sent", trmnl.push())
        self.assertTrue(core.load("trmnl.json", {})["pending"])

    def test_bad_url_is_refused(self):
        with self.assertRaises(S.SettingError):
            S.coerce("trmnl_webhook_url", "trmnl.com/api/x")
        self.assertEqual(S.coerce("trmnl_webhook_url", ""), "")


class TemplatesTest(unittest.TestCase):
    def test_zip_is_flat_with_settings_and_four_views(self):
        out = Path(tempfile.mkdtemp())
        names = zipfile.ZipFile(trmnl.export_zip(out)).namelist()
        self.assertEqual(sorted(names), sorted(trmnl.TEMPLATE_FILES))

    def test_settings_yml_parses(self):
        """TRMNL refuses the whole ZIP ("settings.yml is malformed") over one bad line, e.g. an
        unquoted value with ': ' in it."""
        text = (ROOT / "trmnl" / "settings.yml").read_text()
        for line in text.splitlines():
            m = re.match(r"^\s*-?\s*\w+: (.*)$", line)
            if m and not m.group(1).startswith(("'", '"')):
                self.assertNotIn(": ", m.group(1), line)
        try:
            import yaml
        except ImportError:
            return
        data = yaml.safe_load(text)
        self.assertEqual((data["name"], data["strategy"]), ("House Help", "webhook"))
        self.assertEqual([f["keyname"] for f in data["custom_fields"]], ["about", "webhook_url"])

    def test_templates_use_only_payload_keys_and_no_emoji_or_inline_styles(self):
        keys = {"checked", "next_check", "problem", "setup", "next", "later", "needs", "watches", "wallets", "apps",
                "days", "pick", "open"}
        loop_vars = {"n", "w", "v", "a", "d", "x", "line", "forloop", "hh_icon", "hh_title"}
        import re
        for name in trmnl.TEMPLATE_FILES:
            text = (ROOT / "trmnl" / name).read_text()
            self.assertNotIn("style=", text, name)
            self.assertIsNone(trmnl.NOT_GLYPHS.search(text), name)
            for var in re.findall(r"{{-?\s*([a-z_]+)", text) + re.findall(r"{%-?\s*(?:if|elsif|for \w+ in|unless)\s+([a-z_]+)", text):
                self.assertIn(var, keys | loop_vars, f"{name}: {var}")

    def test_quadrant_shows_only_the_next_visit_and_what_waits_for_you(self):
        import re
        text = (ROOT / "trmnl" / "quadrant.liquid").read_text()
        used = set(re.findall(r"{{-?\s*([a-z_]+)", text) + re.findall(r"{%-?\s*(?:if|elsif|for \w+ in|unless)\s+([a-z_]+)", text))
        self.assertEqual(used - {"hh_title"}, {"next", "needs"})


if __name__ == "__main__":
    unittest.main()