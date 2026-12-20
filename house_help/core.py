"""House Help state: where the data lives, time helpers, the data files and the change log.

Everything the agent and the scheduled check know lives in the plugin's data folder
(`<hermes home>/plugin-data/house-help/`) as small JSON files. `init(data_dir)` points this module
at it; every other module reads `core.DATA` at call time.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, time, timedelta, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import settings as S

DATA: Path = Path(os.environ.get("HOUSE_HELP_DATA") or Path.home() / ".hermes" / "plugin-data" / "house-help")
ST: dict = S.defaults()
TZ: tzinfo = ZoneInfo("UTC")
TZ_NAME = "UTC"

APP_NAMES = {"pronto": "Pronto", "snabbit": "Snabbit"}
PACKAGES = {"pronto": "com.company.pronto", "snabbit": "com.snabbit.customer"}
SERVICE = {"pronto": "Hourly Service", "snabbit": "House Help"}
# Booking lengths (minutes) -> the label each app shows for them on its schedule screen.
LENGTH_LABELS = {"pronto": {30: "0.5 hr", 60: "1 hr", 90: "1.5 hr", 120: "2 hr"},
                 "snabbit": {60: "60 min", 90: "90 min", 120: "2 hrs", 150: "2.5 hrs"}}
CHANGES_DAYS = 3


def init(data_dir: Path | str | None = None) -> None:
    """Point the module at a data folder and load its settings snapshot."""
    global DATA, ST, TZ, TZ_NAME
    if data_dir:
        DATA = Path(data_dir)
    DATA.mkdir(parents=True, exist_ok=True)
    ST = S.load(DATA)
    TZ_NAME = ST.get("timezone") or system_tz_name()
    try:
        TZ = ZoneInfo(TZ_NAME)
    except (ZoneInfoNotFoundError, ValueError):
        TZ_NAME, TZ = "UTC", ZoneInfo("UTC")


def system_tz_name() -> str:
    """The computer's IANA time zone name (Linux and macOS), else UTC."""
    tz = os.environ.get("TZ", "").lstrip(":")
    if tz and "/" in tz:
        return tz
    try:
        link = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in link:
            return link.split("zoneinfo/", 1)[1]
    except OSError:
        pass
    try:
        name = Path("/etc/timezone").read_text().strip()
        if name:
            return name
    except OSError:
        pass
    return "UTC"


# -- time helpers --------------------------------------------------------------------------------

def now() -> datetime:
    return datetime.now(TZ).replace(microsecond=0)


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def parse_iso(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


def day_label(d: date) -> str:
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b')}"


def time_label(hhmm: str) -> str:
    t = datetime.strptime(hhmm, "%H:%M")
    return t.strftime("%I:%M %p").lstrip("0")


def mins(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def parse_clock(text: str) -> str | None:
    """'3:00 pm' / '03:00 PM' / '3 PM' -> '15:00'."""
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m", text, re.I)
    if not m:
        return None
    h, mi = int(m.group(1)) % 12, int(m.group(2) or 0)
    if m.group(3).lower() == "p":
        h += 12
    return f"{h:02d}:{mi:02d}"


WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_day(text: str, today: date | None = None) -> date | None:
    """'Today' / 'Tomorrow' / 'Sunday' / '5 Dec' / 'Dec 5' -> a date near today."""
    today = today or now().date()
    t = text.strip().lower()
    if t.startswith("today"):
        return today
    if t.startswith("tomorrow"):
        return today + timedelta(days=1)
    for i, wd in enumerate(WEEKDAYS):
        if t.startswith(wd) or t == wd[:3]:
            return today + timedelta(days=(i - today.weekday()) % 7)
    m = re.search(r"(\d{1,2})\s*([a-z]{3})|([a-z]{3})\w*\s*(\d{1,2})", t)
    if m:
        dd = int(m.group(1) or m.group(4))
        mon = MONTHS.get((m.group(2) or m.group(3))[:3])
        if mon:
            cands = [date(today.year + k, mon, dd) for k in (-1, 0, 1) if _valid(today.year + k, mon, dd)]
            if cands:
                return min(cands, key=lambda d: abs((d - today).days))
    return None


def _valid(y: int, m: int, d: int) -> bool:
    try:
        date(y, m, d)
        return True
    except ValueError:
        return False


def start_dt(b: dict) -> datetime:
    return datetime.combine(date.fromisoformat(b["date"]), time.fromisoformat(b["start"]), TZ)


def in_progress(b: dict) -> bool:
    return any(w in (b.get("status") or "").lower() for w in ("in progress", "ongoing"))


def end_dt(b: dict) -> datetime:
    """When the visit ends: the app's own "Ends at" once it has started, else start + length."""
    if b.get("ends") and in_progress(b):
        e = datetime.combine(date.fromisoformat(b["date"]), time.fromisoformat(b["ends"]), TZ)
        return e if e >= start_dt(b) - timedelta(hours=2) else e + timedelta(days=1)
    return start_dt(b) + timedelta(minutes=b.get("minutes") or 60)


def current_otp(b: dict) -> tuple[str, str | None]:
    """(label, code) for the OTP that matters now: the check-out ("End") OTP while a visit is in
    progress (the app shows it to end the visit), else the start OTP."""
    if b.get("checkout_otp") and in_progress(b):
        return "End OTP", b["checkout_otp"]
    return "OTP", b.get("otp")


def when_label(b: dict) -> str:
    """'3:00 PM' for a visit not started yet; 'ends at 3:39 PM' while it is in progress."""
    if b.get("ends") and in_progress(b):
        return f"ends at {time_label(b['ends'])}"
    return time_label(b["start"])


# -- schedule ------------------------------------------------------------------------------------

def in_slot_hours(at: datetime) -> bool:
    a, b = int(ST.get("slots_from", 0)), int(ST.get("slots_until", 24))
    h = at.hour
    return a <= h < b if a < b else (h >= a or h < b)


def _due(at: datetime, every: int) -> bool:
    """`at` is the first scheduled check of an `every`-minute slot (checks can start a minute late)."""
    return (at.hour * 60 + at.minute) % every < S.tick_every(ST)


def is_slot_time(at: datetime) -> bool:
    """A check at `at` refreshes every date's slots (plus the bookings list and wallets)."""
    return _due(at, S.slots_every(ST)) and in_slot_hours(at)


def is_watch_time(at: datetime, watching: bool) -> bool:
    """A check at `at` re-reads the dates of pending watches: every `watch_every` minutes, during
    slot hours, and outside them too when `watch_outside_slot_hours` is on."""
    if not watching or not _due(at, S.watch_every(ST)):
        return False
    return in_slot_hours(at) or bool(ST.get("watch_outside_slot_hours"))


def is_bookings_time(at: datetime) -> bool:
    """A check at `at` looks for a booking in its tracking window and pulls its details."""
    return _due(at, S.bookings_every(ST))


def next_slot_refreshes(after: datetime, count: int = 48) -> list[datetime]:
    """The next scheduled slot refreshes (the page picks the first one in the future)."""
    step = S.slots_every(ST)
    base = after.replace(second=0, microsecond=0)
    m = base.hour * 60 + base.minute
    t = base + timedelta(minutes=(step - m % step) % step or step)
    out = []
    for _ in range(24 * 60 // step * 3):
        if in_slot_hours(t):
            out.append(t)
            if len(out) >= count:
                break
        t += timedelta(minutes=step)
    return out


# -- files ---------------------------------------------------------------------------------------

def load(name: str, default):
    try:
        return json.loads((DATA / name).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(name: str, obj) -> None:
    write_json(DATA / name, obj)


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False))
    os.replace(tmp, path)


def log_change(text: str, app: str | None = None, kind: str = "info") -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    with open(DATA / "history.jsonl", "a") as f:
        f.write(json.dumps({"at": iso(now()), "app": app, "kind": kind, "text": text}, ensure_ascii=False) + "\n")


def recent_changes(days: int = CHANGES_DAYS) -> list[dict]:
    cutoff = now() - timedelta(days=days)
    out = []
    try:
        for line in (DATA / "history.jsonl").read_text().splitlines():
            try:
                e = json.loads(line)
                if parse_iso(e["at"]) >= cutoff:
                    out.append(e)
            except (ValueError, KeyError, TypeError):
                continue
    except FileNotFoundError:
        pass
    return out[::-1][:40]


# -- bookings ------------------------------------------------------------------------------------

def booking_text(b: dict) -> str:
    d = date.fromisoformat(b["date"])
    return f"{APP_NAMES[b['app']]} · {day_label(d)}, {when_label(b)} · {b.get('minutes') or '?'} min"


def active_bookings(bookings: dict | None = None) -> list[dict]:
    bookings = load("bookings.json", {}) if bookings is None else bookings
    return sorted((b for b in bookings.values() if not b.get("ended")), key=start_dt)


def in_visit_window(b: dict, at: datetime | None = None) -> bool:
    at = at or now()
    s = start_dt(b)
    before = int(ST.get("track_before_start", 60))
    after = int(ST.get("track_after_end", 180))
    return s - timedelta(minutes=before) <= at <= end_dt(b) + timedelta(minutes=after)


def length_label(app: str, minutes: int | None) -> str | None:
    return LENGTH_LABELS.get(app, {}).get(minutes or 0)