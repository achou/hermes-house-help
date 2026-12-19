"""Every user setting, its type, default and allowed values: the one source of truth.

`plugin.yaml`'s `config_schema` mirrors SCHEMA (tests/test_settings.py keeps them identical), so
Hermes shows the same settings in `hermes plugins config house-help` and the Desktop Plugins tab.

The scheduled check and the agent's fast command path run outside Hermes's plugin context, so the
Hermes CLI entry point writes the effective settings to `<data>/settings.json` on every run
(`write_snapshot`) and everything else reads that snapshot (`load`).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

LENGTH_CHOICES = {"pronto": ("30", "60", "90", "120"), "snabbit": ("60", "90", "120", "150")}

# key: (type, default, choices or None, label, description)
SCHEMA: dict[str, tuple[str, object, tuple | None, str, str]] = {
    # Apps and booking
    "pronto": ("bool", True, None, "Use Pronto", "Check and book on Pronto."),
    "snabbit": ("bool", True, None, "Use Snabbit", "Check and book on Snabbit."),
    "first_choice": ("str", "pronto", ("pronto", "snabbit"), "First choice",
                     "Which app to try first when both have a slot."),
    "pronto_length": ("str", "60", LENGTH_CHOICES["pronto"], "Pronto booking length (minutes)",
                      "30, 60, 90 or 120. Only this length is refreshed in the background."),
    "snabbit_length": ("str", "60", LENGTH_CHOICES["snabbit"], "Snabbit booking length (minutes)",
                       "60, 90, 120 or 150. Only this length is refreshed in the background."),
    "pronto_price_cap": ("int", 250, None, "Pronto price cap (₹)",
                         "Highest listed price (before fees and tax) for your Pronto length. 0 = always ask."),
    "snabbit_price_cap": ("int", 250, None, "Snabbit price cap (₹)",
                          "Highest listed price (before fees and tax) for your Snabbit length. 0 = always ask."),
    "nearby_window": ("int", 60, None, "Nearby window (minutes)",
                      "When the exact time asked for isn't open, how far either side to look."),
    "watch_window": ("int", 60, None, "Default watch window (± minutes)", "Time window for a new watch."),
    "expert": ("str", "Best Available", None, "Expert preference", "Expert to choose when booking."),
    "ask_before_second_visit": ("bool", True, None, "Ask before a second visit",
                                "Ask before booking a second visit on a day that already has one."),
    "confirm_before_paying": ("bool", True, None, "Confirm before paying",
                              "Ask before every booking. Watches you confirmed still book on their own."),
    # Money
    "wallet_alert": ("int", 500, None, "Low wallet alert (₹)",
                     "Tell you once when a wallet drops below this amount."),
    # Schedule
    "slots_every": ("str", "60", ("15", "30", "60", "120", "180"), "Slot refresh every (minutes)",
                    "How often every date's open slots are refreshed. The bookings list and wallets are read at "
                    "the same time."),
    "watch_every": ("str", "15", ("10", "15", "20", "30", "60", "120", "180"), "Watch check every (minutes)",
                    "While a watch is pending, how often its dates are checked for an open slot (only the "
                    "watched dates, so it's quicker than a full slot refresh)."),
    "bookings_every": ("str", "15", ("10", "15", "20", "30", "60"), "Bookings check every (minutes)",
                       "How often to check for a booking in its tracking window and pull its details "
                       "(time, OTP, expert, status)."),
    "slots_from": ("int", 0, None, "Slot refresh from (hour)", "Hour (0-23) slot refreshes start."),
    "slots_until": ("int", 24, None, "Slot refresh until (hour)",
                    "Hour (1-24) slot refreshes stop. Bookings are checked at any hour."),
    "watch_outside_slot_hours": ("bool", False, None, "Watches: check outside slot hours",
                                 "While a watch is pending, keep checking the watched dates every watch_every "
                                 "minutes outside slots_from-slots_until too. Off = watches are checked only "
                                 "during slot hours."),
    "track_before_start": ("int", 60, None, "Start tracking (minutes before the visit)",
                           "How many minutes before a booking starts to begin pulling its details."),
    "track_after_end": ("int", 180, None, "Stop tracking (minutes after the visit ends)",
                        "How many minutes after a booking ends to keep pulling its details."),
    # Phone
    "phone_serial": ("str", "", None, "Phone serial", "Which phone to use (set by setup)."),
    "screen_off": ("bool", True, None, "Screen off after checks", "Turn the phone's screen off after each check."),
    "pronto_rating": ("str", "5", ("skip", "1", "2", "3", "4", "5"), "Pronto rating after a visit",
                      "Stars to give when Pronto asks you to rate a finished visit, or skip. Never adds the "
                      "expert to favourites, never posts a public review."),
    "snabbit_rating": ("str", "5", ("skip", "1", "2", "3", "4", "5"), "Snabbit rating after a visit",
                       "Stars to give when Snabbit asks you to rate a finished visit, or skip. Never adds the "
                       "expert to favourites, never posts a public review."),
    # You
    "owner_name": ("str", "", None, "Your name", "Your name in messages. Empty = 'you'."),
    "timezone": ("str", "", None, "Time zone", "For example Asia/Kolkata. Empty = the computer's time zone."),
    "day_starts_at": ("int", 0, None, "Day starts at (hour)",
                      "For night owls: before this hour, 'tomorrow' means the coming daytime."),
    "preferred_slots": ("str", "", None, "Preferred slots", "Times to highlight on the page, and the default time when you ask to book a day without naming one, e.g. 14:00-15:00."),
    "page": ("bool", True, None, "Status page", "Write the status page after every check."),
    # Screen
    "trmnl_webhook_url": ("str", "", None, "TRMNL webhook URL",
                          "Webhook URL of your House Help plugin on TRMNL (its settings page shows it). Empty = off. Keep it private: anyone with it can change your screen."),
}

APPS = ("pronto", "snabbit")


class SettingError(ValueError):
    pass


def coerce(key: str, value) -> object:
    """Validate and convert a raw value (from config.yaml, the CLI or the Desktop form)."""
    if key not in SCHEMA:
        raise SettingError(f"unknown setting {key!r}; see `hermes house-help settings`")
    typ, default, choices, _label, _desc = SCHEMA[key]
    if value is None:
        return default
    if typ == "bool":
        if isinstance(value, bool):
            out: object = value
        elif str(value).strip().lower() in ("true", "yes", "on", "1"):
            out = True
        elif str(value).strip().lower() in ("false", "no", "off", "0"):
            out = False
        else:
            raise SettingError(f"{key} must be true or false")
    elif typ == "int":
        try:
            out = int(str(value).strip().replace("₹", "").replace(",", ""))
        except ValueError:
            raise SettingError(f"{key} must be a whole number") from None
        if out < 0:
            raise SettingError(f"{key} can't be negative")
    else:
        out = str(value).strip()
        if typ == "str" and isinstance(value, (int, float)) and not isinstance(value, bool):
            out = str(int(value))
    if choices is not None and out not in choices:
        allowed = ", ".join(c for c in choices if c) or "(empty)"
        raise SettingError(f"{key} must be one of: {allowed}")
    if key == "slots_from" and not 0 <= int(out) <= 23:
        raise SettingError("slots_from must be an hour from 0 to 23")
    if key == "slots_until" and not 1 <= int(out) <= 24:
        raise SettingError("slots_until must be an hour from 1 to 24")
    if key == "day_starts_at" and not 0 <= int(out) <= 12:
        raise SettingError("day_starts_at must be an hour from 0 to 12")
    if key == "timezone" and out:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(str(out))
        except (ZoneInfoNotFoundError, ValueError):
            raise SettingError(f"unknown time zone {out!r} (use a name like Asia/Kolkata)") from None
    if key == "preferred_slots" and out:
        parse_window(str(out))
    if key == "trmnl_webhook_url" and out and not str(out).startswith(("https://", "http://")):
        raise SettingError("trmnl_webhook_url must be the https:// address from your TRMNL plugin's settings")
    return out


def parse_window(text: str) -> tuple[str, str]:
    """'14:00-15:00' -> ('14:00', '15:00')."""
    import re
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*", text)
    if not m:
        raise SettingError("preferred_slots must look like 14:00-15:00")
    a = f"{int(m.group(1)):02d}:{m.group(2)}"
    b = f"{int(m.group(3)):02d}:{m.group(4)}"
    return a, b


def effective(getter) -> dict:
    """All settings, with getter(key) (the plugin's config) over the defaults. Bad values fall back
    to the default and are reported under '_problems'."""
    out: dict = {}
    problems = []
    for key, (_typ, default, *_rest) in SCHEMA.items():
        raw = getter(key)
        try:
            out[key] = coerce(key, raw)
        except SettingError as e:
            out[key] = default
            problems.append(str(e))
    if problems:
        out["_problems"] = problems
    return out


def defaults() -> dict:
    return {k: v[1] for k, v in SCHEMA.items()}


SNAPSHOT = "settings.json"


def write_snapshot(data_dir: Path, values: dict) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    tmp = data_dir / (SNAPSHOT + ".tmp")
    tmp.write_text(json.dumps(values, indent=1, ensure_ascii=False))
    os.replace(tmp, data_dir / SNAPSHOT)


def load(data_dir: Path) -> dict:
    """The last effective settings the Hermes entry point saw, over the defaults."""
    out = defaults()
    try:
        saved = json.loads((data_dir / SNAPSHOT).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return out
    for key in SCHEMA:
        if key in saved:
            try:
                out[key] = coerce(key, saved[key])
            except SettingError:
                pass
    return out


# -- derived values -------------------------------------------------------------------------------

def apps_enabled(st: dict) -> list[str]:
    """Enabled apps, first choice first."""
    on = [a for a in APPS if st.get(a)]
    first = st.get("first_choice", "pronto")
    return sorted(on, key=lambda a: (a != first, APPS.index(a)))


def length(st: dict, app: str) -> int | None:
    v = st.get(f"{app}_length") or ""
    return int(v) if v else None


def cap(st: dict, app: str) -> int:
    return int(st.get(f"{app}_price_cap") or 0)


def slots_every(st: dict) -> int:
    return int(st.get("slots_every") or 30)


def bookings_every(st: dict) -> int:
    return int(st.get("bookings_every") or 15)


def watch_every(st: dict) -> int:
    return int(st.get("watch_every") or 15)


def tick_every(st: dict) -> int:
    """The scheduled check runs this often: the largest step all three intervals land on."""
    from math import gcd
    return gcd(gcd(slots_every(st), bookings_every(st)), watch_every(st))


def cron_schedule(st: dict) -> str:
    t = tick_every(st)
    return "0 * * * *" if t >= 60 else f"*/{t} * * * *"


def owner(st: dict) -> str:
    return st.get("owner_name") or "you"