"""The scheduled check: reads both apps on the phone, keeps the data files current, prints alerts.

Modes:
  tick     the scheduled job. On a slot-refresh tick (every `slots_every` minutes): a tracked
           booking first (page updated at once), then wallets + the bookings list, then every date's
           open slots + watches. On a watch tick (every `watch_every` minutes, a watch pending): the
           same, but only the watched dates. On a bookings tick (every `bookings_every` minutes): only
           a booking in its tracking window; exits without touching the phone when none is.
  refresh  forced: status check now, near visits first (--slots: a slot scan too).
  slots    the slot scan alone.

Prints one line per alert (user-facing text for the agent's chat); prints nothing when there's
nothing to tell, so the cron delivery stays silent. Never books or pays: a watch match is printed
as a WATCH MATCH line for the agent to act on.
"""
from __future__ import annotations

import fcntl
import json
import signal
import time
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

from . import apps, core, page, phone
from . import settings as S
from .core import (APP_NAMES, active_bookings, booking_text, day_label, in_visit_window, iso, load,
                   end_dt, log_change, mins, now, parse_iso, save, start_dt, time_label)

ENDED_RX = ("completed", "cancel", "unfulfil", "expired", "failed", "no expert", "not assigned", "refund")
CANCEL_RX = ("cancel", "unfulfil", "expired", "failed", "no expert", "not assigned", "refund")


def export() -> None:
    page.export()


class Run:
    def __init__(self, mode: str):
        self.mode = mode
        self.alerts: list[str] = []
        self.problems: dict[str, str] = {}
        self.meta = load("tracker.json", {})
        self.bookings = load("bookings.json", {})
        self.wallets = load("wallets.json", {})
        self.st = core.ST

    # -- reading ------------------------------------------------------------------------------

    def read_app(self, app: str, *, detail_for: list[dict] | None = None, wallet: bool = True) -> None:
        """Status read: wallet + upcoming bookings (+ detail pages for near visits). Watch runs skip
        the wallet (the hourly slot refresh reads it)."""
        reader = apps.READERS[app]()
        for attempt in (1, 2):
            try:
                nodes = reader.home()
                if wallet:
                    self.update_wallet(app, reader.wallet(nodes))
                seen = reader.bookings()
                if detail_for:
                    self.read_details(reader, seen, detail_for)
                self.merge_bookings(app, seen)
                apps.go_home()
                self.problems.pop(app, None)
                return
            except (apps.ReadError, phone.PhoneError, KeyError, IndexError, ValueError) as e:
                self.problems[app] = f"{e}"
                if attempt == 2:
                    self.problems[app] += f" (screenshot: {phone.shot(f'{app}-problem')})"
            except Exception as e:  # unexpected: keep going with the other app
                self.problems[app] = f"{type(e).__name__}: {e}"
                with open(core.DATA / "tracker-error.log", "a") as f:
                    f.write(f"{iso(now())} {app}\n{traceback.format_exc()}\n")
                break
        apps.go_home()

    def scan_slots(self, app: str, yield_fn, minutes: int, dates: set[str] | None = None,
                   key: str | None = None) -> list[dict] | None:
        """Slot read for one app and length; yield_fn is called between dates so a visit read can cut in."""
        reader = apps.READERS[app]()
        key = key or f"{app}-slots"
        for attempt in (1, 2):
            try:
                yield_fn()
                reader.home()
                days = reader.slots(yield_fn, minutes=minutes, dates=dates)
                apps.go_home()
                self.problems.pop(key, None)
                return days
            except SlotScanAborted:
                raise
            except (apps.ReadError, phone.PhoneError, KeyError, IndexError, ValueError) as e:
                self.problems[key] = f"{e}"
                if attempt == 2:
                    self.problems[key] += f" (screenshot: {phone.shot(f'{app}-slots-problem')})"
            except Exception as e:
                self.problems[key] = f"{type(e).__name__}: {e}"
                with open(core.DATA / "tracker-error.log", "a") as f:
                    f.write(f"{iso(now())} {key}\n{traceback.format_exc()}\n")
                break
        apps.go_home()
        return None

    def read_details(self, reader, seen, wanted) -> None:
        for b in wanted:
            same_day = [c for c in seen if c["date"] == b["date"] and c.get("start")]
            if not same_day:
                continue
            card = min(same_day, key=lambda c: abs(mins(c["start"]) - mins(b["start"])))
            info = reader.detail(card)
            for k in ("otp", "checkout_otp", "start", "minutes", "ends"):
                if info.get(k):
                    card[k] = info[k]
            card["detail"] = info.get("detail")
            if info.get("screen"):
                Path(info["screen"]).replace(core.DATA / "booking-screen.png")

    # -- wallets ------------------------------------------------------------------------------

    def update_wallet(self, app: str, w: dict) -> None:
        limit = int(self.st.get("wallet_alert", 200))
        old = self.wallets.get(app, {})
        if w["balance"] is None:
            return  # unreadable this time: keep the last good reading and its alert state
        low = limit > 0 and w["balance"] < limit
        if low and not old.get("low_alerted"):
            self.alerts.append(f"{APP_NAMES[app]} wallet is ₹{w['balance']:g}, below your ₹{limit} alert. "
                               f"Top it up before the next booking.")
            log_change(f"{APP_NAMES[app]} wallet low: ₹{w['balance']:g}", app, "wallet")
        if old.get("balance") is not None and w["balance"] > old["balance"] + 1:
            log_change(f"{APP_NAMES[app]} wallet topped up: ₹{old['balance']:g} → ₹{w['balance']:g}", app, "wallet")
        self.wallets[app] = {**w, "at": iso(now()), "low": low, "low_alerted": low}

    # -- bookings -----------------------------------------------------------------------------

    def merge_bookings(self, app: str, seen: list[dict]) -> None:
        today = now().date()
        mine = [b for b in self.bookings.values() if b["app"] == app and not b.get("ended")]
        matched: set[str] = set()
        for s in seen:
            if not s.get("start") or date.fromisoformat(s["date"]) < today - timedelta(days=1):
                continue
            status = (s.get("status") or "").lower()
            cands = [b for b in mine if b["date"] == s["date"] and b["id"] not in matched]
            b = min(cands, key=lambda b: abs(mins(b["start"]) - mins(s["start"])), default=None)
            if b is None:
                if any(w in status for w in ENDED_RX):
                    continue  # an old/cancelled booking we never tracked
                self.add_booking(app, s)
                continue
            matched.add(b["id"])
            self.compare(b, s)
        for b in mine:
            if b["id"] in matched or b.get("ended"):
                continue
            if now() > end_dt(b):
                self.end(b, "Completed")
            else:
                self.end(b, "Not in app")
                self.alerts.append(f"{booking_text(b)} is no longer in {APP_NAMES[app]}'s upcoming list — "
                                   f"probably cancelled. {self.open_that_day(b)}")
        after = int(self.st.get("track_after_end", 180))
        for b in mine:
            if not b.get("ended") and now() > end_dt(b) + timedelta(minutes=after):
                self.end(b, b.get("status") or "Completed")

    def add_booking(self, app: str, s: dict) -> None:
        bid = f"{app}-{s['date']}-{s['start'].replace(':', '')}"
        b = {"id": bid, "app": app, "date": s["date"], "start": s["start"], "original_start": s["start"],
             "minutes": s.get("minutes"), "service": s.get("service"), "status": s.get("status") or "Upcoming",
             "otp": s.get("otp"), "expert": s.get("expert"), "price": s.get("price"), "raw": s.get("raw"),
             "first_seen": iso(now()), "last_seen": iso(now()), "source": "tracker", "ended": False}
        self.bookings[bid] = b
        log_change(f"Booking found: {booking_text(b)} ({b['status']})", app, "booking")

    def compare(self, b: dict, s: dict) -> None:
        """Visit updates (OTP, time, status) go to the page only; a cancellation also goes to chat."""
        b["last_seen"] = iso(now())
        b["raw"] = s.get("raw") or b.get("raw")
        if s.get("detail"):
            b["detail"] = s["detail"]
        if s.get("start") and s["start"] != b["start"]:
            old = time_label(b["start"])
            b["start"] = s["start"]
            log_change(f"Time changed: {booking_text(b)} (was {old})", b["app"], "time")
        if s.get("ends"):
            b["ends"] = s["ends"]
        if s.get("checkout_otp") and s["checkout_otp"] != b.get("checkout_otp"):
            b["checkout_otp"] = s["checkout_otp"]
            log_change(f"Check-out OTP {b['checkout_otp']} for {booking_text(b)}", b["app"], "otp")
        if s.get("otp") and s["otp"] != b.get("otp"):
            b["otp"] = s["otp"]
            log_change(f"OTP {b['otp']} for {booking_text(b)}", b["app"], "otp")
        if s.get("minutes") and not b.get("minutes"):
            b["minutes"] = s["minutes"]
        status = s.get("status")
        if status and status != b.get("status"):
            log_change(f"{booking_text(b)}: {b.get('status')} → {status}", b["app"], "status")
            b["status"] = status
            low = status.lower()
            if any(w in low for w in CANCEL_RX):
                self.end(b, status)
                d = date.fromisoformat(b["date"])
                self.alerts.append(f"{APP_NAMES[b['app']]} cancelled your booking: {day_label(d)}, "
                                   f"{time_label(b['start'])} · {b.get('minutes') or '?'} min ({status}). "
                                   f"{self.open_that_day(b)}")
            elif "complet" in low:
                self.end(b, status)

    def end(self, b: dict, status: str) -> None:
        b["ended"] = True
        b["status"] = status
        b["ended_at"] = iso(now())
        log_change(f"{booking_text(b)}: {status}", b["app"], "ended")

    def open_that_day(self, b: dict) -> str:
        slots = load("slots.json", {})
        day = next((d for d in slots.get("days", []) if d["date"] == b["date"]), None)
        if not day:
            return "Reply 'book' and I'll look for another slot."
        parts = []
        for app in S.apps_enabled(self.st):
            times = (day.get(app) or {}).get("times") or []
            if times:
                parts.append(f"{APP_NAMES[app]} {', '.join(time_label(t) for t in times[:8])}")
        at = parse_iso(slots.get("scanned_at"))
        when = f" (as of {at.strftime('%-I:%M %p')})" if at else ""
        return (f"Still open that day{when}: " + "; ".join(parts) + ". Reply 'book <time>' to book one."
                if parts else "Nothing else was open that day at the last scan.")

    # -- slots + watches ----------------------------------------------------------------------

    def save_slots(self, app: str, minutes: int, days: list[dict], touch_scan_time: bool = True) -> None:
        slots = load("slots.json", {"days": []})
        by_date = {d["date"]: d for d in slots.get("days", []) if date.fromisoformat(d["date"]) >= now().date()}
        for d in by_date.values():  # a scan for another length (the setting changed) is out of date
            if (d.get(app) or {}).get("minutes") not in (None, minutes):
                d.pop(app, None)
        for d in days:
            entry = by_date.setdefault(d["date"], {"date": d["date"], "label": day_label(date.fromisoformat(d["date"]))})
            entry[app] = {k: d.get(k) for k in ("minutes", "times", "price", "list_price", "note")} | {"at": iso(now())}
        slots["days"] = sorted(by_date.values(), key=lambda d: d["date"])
        slots["scanned_at" if touch_scan_time else "watch_scanned_at"] = iso(now())
        save("slots.json", slots)

    def save_extra(self, app: str, minutes: int, days: list[dict]) -> None:
        """Slots for a watch's own length (only its dates)."""
        slots = load("slots.json", {"days": []})
        extra = slots.setdefault("extra", {})
        bucket = extra.setdefault(f"{app}:{minutes}", {})
        for d in days:
            bucket[d["date"]] = {k: d.get(k) for k in ("times", "price", "list_price", "note")} | {"at": iso(now())}
        for k in list(bucket):
            if date.fromisoformat(k) < now().date():
                bucket.pop(k)
        save("slots.json", slots)

    def watch_lengths(self) -> dict[tuple[str, int], set[str]]:
        """(app, length) -> dates, for active watches that asked for a length other than the app's."""
        need: dict[tuple[str, int], set[str]] = {}
        enabled = S.apps_enabled(self.st)
        for w in load("watches.json", []):
            if not w.get("active", True) or not w.get("length"):
                continue
            for app in [a for a in (w.get("apps") or enabled) if a in enabled]:
                L = int(w["length"])
                if L != S.length(self.st, app) and core.length_label(app, L):
                    need.setdefault((app, L), set()).add(w["date"])
        return need

    def check_watches(self) -> None:
        watches = load("watches.json", [])
        approvals = load("approvals.json", [])
        slots = load("slots.json", {})
        by_date = {d["date"]: d for d in slots.get("days", [])}
        extra = slots.get("extra", {})
        today = now().date()
        for w in watches:
            if not w.get("active", True):
                continue
            wd = date.fromisoformat(w["date"])
            label = f"{day_label(wd)} {time_label(w['time'])}"
            w["last_checked"] = iso(now())
            target = mins(w["time"])
            window = int(w.get("window", 0))
            day_bookings = [b for b in self.bookings.values() if b["date"] == w["date"] and not b.get("ended")]
            # A booking inside the window (made by the watch, the agent or the user) settles it:
            # tell the user in chat, then close.
            inside_b = [b for b in day_bookings if b.get("start") and abs(mins(b["start"]) - target) <= window]
            if inside_b:
                b = inside_b[0]
                w.update(active=False, status_text=f"booked: {booking_text(b)}", ended_at=iso(now()))
                w.pop("hold", None)
                self.alerts.append(f"Stopped watching {label} (±{window} min): {booking_text(b)} is booked.")
                log_change(f"Watch {label} done — {booking_text(b)}", None, "watch")
                approvals = [a for a in approvals if a.get("watch_id") != w["id"]]
                continue
            if wd < today:
                w.update(active=False, status_text="day passed, nothing booked", ended_at=iso(now()))
                self.alerts.append(f"Stopped watching {label}: the day passed and nothing was booked.")
                log_change(f"Watch {label} ended unbooked", None, "watch")
                approvals = [a for a in approvals if a.get("watch_id") != w["id"]]
                continue
            # A new visit that day outside the window: the user may not want a second one any more.
            # Pause (no booking on its own) and ask, unless they turned that question off.
            if "existing" not in w:  # a watch from before this rule: what's booked now was known
                w["existing"] = [b["id"] for b in day_bookings]
            new = [b for b in day_bookings if b["id"] not in set(w["existing"])]
            if new and not self.st.get("ask_before_second_visit", True):
                w["existing"] = sorted(set(w["existing"]) | {b["id"] for b in new})
                new = []
            if new:
                if not w.get("hold"):
                    w["hold"] = True
                    text = (f"You now have {booking_text(new[0])}. Still want a visit around {time_label(w['time'])} "
                            f"that day too? I've paused that watch and won't book it until you say.")
                    approvals = [a for a in approvals if a.get("watch_id") != w["id"]]
                    approvals.append({"id": f"a-{w['id']}", "kind": "watch-second", "watch_id": w["id"],
                                      "date": w["date"], "text": text, "asked_at": iso(now())})
                    self.alerts.append(text)
                    log_change(f"Watch {label} paused: {booking_text(new[0])} booked that day", None, "watch")
                w["status_text"] = "paused: another visit was booked that day, waiting for you"
                continue
            if w.pop("hold", None):  # the other visit went away: carry on
                approvals = [a for a in approvals if not (a.get("watch_id") == w["id"] and a.get("kind") == "watch-second")]
            inside, other = [], []
            w_apps = [a for a in (w.get("apps") or S.apps_enabled(self.st)) if a in S.apps_enabled(self.st)]
            for app in w_apps:
                app_len = S.length(self.st, app)
                L = int(w.get("length") or app_len or 0)
                if not core.length_label(app, L):
                    continue  # this app doesn't offer that length
                if L == app_len:
                    info = (by_date.get(w["date"]) or {}).get(app) or {}
                    cap = int(w.get("max_price") or S.cap(self.st, app))
                else:
                    info = extra.get(f"{app}:{L}", {}).get(w["date"]) or {}
                    cap = int(w.get("max_price") or 0)
                for t in info.get("times") or []:
                    price = info.get("price")
                    opt = {"app": app, "time": t, "price": price, "minutes": L,
                           "over_cap": cap <= 0 or price is None or price > cap, "gap": abs(mins(t) - target)}
                    (inside if opt["gap"] <= window else other).append(opt)
            order = {a: i for i, a in enumerate(w_apps)}
            good = sorted([o for o in inside if not o["over_cap"]], key=lambda o: (o["gap"], order[o["app"]]))
            if good:
                o = good[0]
                recent = parse_iso(w.get("matched_at"))
                w["status_text"] = f"open: {APP_NAMES[o['app']]} {time_label(o['time'])} — booking"
                if not recent or now() - recent > timedelta(hours=2):
                    w["matched_at"] = iso(now())
                    self.alerts.append(
                        f"WATCH MATCH {w['id']}: {APP_NAMES[o['app']]} {day_label(wd)} {time_label(o['time'])}, "
                        f"{o['minutes']} min, ₹{o['price']:g} listed. The user pre-confirmed this watch: book it now "
                        f"(house-help skill → Watches), then report.")
                approvals = [a for a in approvals if a.get("watch_id") != w["id"]]
                continue
            options = sorted(inside + other, key=lambda o: (o["gap"], order[o["app"]]))[:6]
            if options:
                over = bool(inside) and all(o["over_cap"] for o in inside)
                w["status_text"] = ("open but above price, waiting for you" if over
                                    else "open but at other times, waiting for you")
                text = f"{label} isn't open within your terms. Open that day: " + "; ".join(
                    f"{APP_NAMES[o['app']]} {time_label(o['time'])} ({o['minutes']} min, "
                    f"{'₹%g' % o['price'] if o['price'] is not None else 'price ?'}"
                    f"{', above cap' if o['over_cap'] else ''})" for o in options) + ". Book one?"
                wd_s = wd.strftime("%a")
                if len(options) == 1:
                    o = options[0]
                    short = (f"Book {APP_NAMES[o['app']]} {wd_s} {time_label(o['time'])}?"
                             + (f" ₹{o['price']:g}" if o["price"] is not None else ""))
                elif len(options) == 2:
                    short = f"{wd_s}: " + " or ".join(f"{APP_NAMES[o['app']]} {time_label(o['time'])}" for o in options) + "?"
                else:
                    short = f"{wd_s} {time_label(w['time'])} isn't open. Pick from {len(options)} other times?"
                sig = json.dumps([(o["app"], o["time"]) for o in options])
                prev = next((a for a in approvals if a.get("watch_id") == w["id"]), None)
                if not prev or prev.get("signature") != sig:
                    approvals = [a for a in approvals if a.get("watch_id") != w["id"]]
                    approvals.append({"id": f"a-{w['id']}", "kind": "watch", "watch_id": w["id"], "date": w["date"],
                                      "text": text, "short": short, "asked_at": iso(now()), "slot_open": True,
                                      "signature": sig})
                    self.alerts.append(text)
                else:
                    prev["slot_open"] = True
            else:
                w["status_text"] = "slots not open yet"
                if any(a.get("watch_id") == w["id"] for a in approvals):
                    approvals = [a for a in approvals if a.get("watch_id") != w["id"]]
                    self.alerts.append(f"The other slots for {label} have gone. Still watching.")
                if wd == today + timedelta(days=1) and not w.get("day_before_alerted") and now().hour >= 8:
                    w["day_before_alerted"] = True
                    self.alerts.append(f"Still nothing open for {label} (it's tomorrow). Still watching.")
        approvals = [a for a in approvals if not a.get("date") or date.fromisoformat(a["date"]) >= today]
        save("watches.json", watches)
        save("approvals.json", approvals)

    # -- finish -------------------------------------------------------------------------------

    def report_problems(self, scope: set[str]) -> None:
        """Alert on new problems and log recoveries, only for the keys this run checked."""
        known = dict(self.meta.get("problems", {}))
        for key in scope:
            label = problem_label(key)
            if key in self.problems and key not in known:
                self.alerts.append(f"Couldn't read {label}: {self.problems[key]}")
                log_change(f"Problem reading {label}: {self.problems[key]}", key.split("-")[0], "problem")
            if key not in self.problems and key in known:
                log_change(f"{label} reads fine again", key.split("-")[0], "problem")
                known.pop(key)
            if key in self.problems:
                known[key] = self.problems[key]
        self.meta["problems"] = known

    def publish(self, visit_read: bool = False) -> None:
        """Save bookings + wallets and rewrite the page now."""
        save("bookings.json", self.bookings)
        save("wallets.json", self.wallets)
        if visit_read:
            self.meta["last_visit_read_at"] = iso(now())
            save("tracker.json", self.meta)
        export()

    def finish(self, scope: set[str]) -> None:
        """Status/visit runs (they hold the data lock throughout)."""
        self.report_problems(scope)
        save("bookings.json", self.bookings)
        save("wallets.json", self.wallets)
        mine = [self.problems[k] for k in scope if k in self.problems]
        self.meta["last_check"] = {"at": iso(now()), "mode": self.mode, "ok": not mine, "problems": mine}
        if not mine:
            self.meta["last_ok_at"] = iso(now())
        self.meta["next_check_by"] = iso(next_check())
        save("tracker.json", self.meta)
        export()
        emit(self.alerts)

    def finish_slots(self, results: dict, extras: dict, aborted: bool, paused: int = 0,
                     watch_only: bool = False) -> None:
        """Slot scan: called under the data lock after the phone is released. Reloads anything a
        visit read during the scan may have written. A watch-only scan (outside slot hours) read
        only the watched dates, so it doesn't move the page's "Open slots as of" time."""
        self.meta = load("tracker.json", {})
        self.bookings = load("bookings.json", {})
        for app, (minutes, days) in results.items():
            self.save_slots(app, minutes, days, touch_scan_time=not watch_only)
        for (app, minutes), days in extras.items():
            self.save_extra(app, minutes, days)
        self.check_watches()
        full_keys = {f"{a}-slots" for a in S.apps_enabled(self.st)}
        keys = {f"{a}-slots" for a in results} if aborted or watch_only else full_keys
        self.report_problems(keys | {k for k in self.problems if k.endswith("-watch")})
        if results and not watch_only:
            self.meta["last_full_at"] = iso(now())
        self.meta["last_slot_scan"] = {"at": iso(now()), "apps": sorted(results), "aborted": aborted,
                                       "stepped_aside": paused, "watch_only": watch_only}
        self.meta["next_check_by"] = iso(next_check())
        save("tracker.json", self.meta)
        export()
        emit(self.alerts)


def emit(alerts: list[str]) -> None:
    for a in alerts:
        print(a, flush=True)


class SlotScanAborted(Exception):
    """The phone stayed claimed too long; the scan stops and saves what it has."""


def problem_label(key: str) -> str:
    app, _, kind = key.partition("-")
    suffix = {"slots": " slots", "watch": " slots for a watch"}.get(kind, "")
    return APP_NAMES.get(app, app) + suffix


def next_check() -> datetime:
    """When the next full scan should have finished by (the page warns when it's long past)."""
    nxt = core.next_slot_refreshes(now(), 1)
    return nxt[0] if nxt else now() + timedelta(hours=1)


def phone_claimed() -> bool:
    c = load("phone-claim.json", {})
    until = parse_iso(c.get("until"))
    return bool(until and until > now())


# -- order of work, locks -------------------------------------------------------------------------
# ONE scheduled job ("tick", every gcd(slots_every, bookings_every) minutes) decides from the clock
# what to do, most urgent first:
#   slot-refresh tick  a booking in its tracking window is read FIRST (time, OTP, expert, status,
#                      screen) and the page updated at once; then the other app's wallet + bookings
#                      list; then the slot refresh of every date + watches. If a booking is tracked
#                      and bookings_every minutes pass during the refresh, it pauses between dates,
#                      re-reads that booking, then carries on.
#   bookings tick      only when a booking is in its tracking window: read it. Otherwise exit
#                      without touching the phone.
# The scheduler never overlaps two runs of the job. Locks guard against the agent's own phone use
# and manual refreshes: data/.tracker.lock (data files), data/.phone.lock (phone). The slot scan
# holds only the phone lock while scanning, and its mid-scan visit read takes the data lock only
# if it's free, so nothing can deadlock.

DATA_LOCK = ".tracker.lock"
SLOT_MAX_PAUSE = timedelta(minutes=10)  # the agent holding the phone longer: save what's scanned, stop


def visit_every() -> timedelta:
    return timedelta(minutes=S.bookings_every(core.ST))


class PhoneHold:
    """The slot scan's hold on the phone. Between dates it steps aside while the agent has claimed
    the phone (e.g. to book a watch match), and re-reads a near visit when one is due."""

    def __init__(self, f):
        self.f = f
        self.held = False
        self.paused = 0

    def take(self) -> None:
        end = now() + SLOT_MAX_PAUSE
        while phone_claimed():
            if now() > end:
                raise SlotScanAborted(f"the phone stayed claimed for {SLOT_MAX_PAUSE.seconds // 60} min")
            time.sleep(3)
        fcntl.flock(self.f, fcntl.LOCK_EX)
        self.held = True

    def between_dates(self) -> bool:
        """True when the phone was used meanwhile, so the slot reader re-opens its screen."""
        used = False
        if phone_claimed():
            self.paused += 1
            fcntl.flock(self.f, fcntl.LOCK_UN)
            self.held = False
            self.take()
            used = True
        if visit_read_due():
            used = mid_scan_visit_read() or used
        return used


def phone_problem(mode: str, key: str, message: str, alert: str) -> None:
    meta = load("tracker.json", {})
    known = meta.get("problems", {})
    if key not in known:
        print(alert, flush=True)
        log_change(message, None, "problem")
    meta["problems"] = {**known, key: message}
    meta["last_check"] = {"at": iso(now()), "mode": mode, "ok": False, "problems": [message]}
    save("tracker.json", meta)
    export()


def phone_ready(mode: str) -> bool:
    """The configured phone is connected and is the one setup saw. Records + alerts once if not."""
    dev = phone.device()
    if not dev.get("serial"):
        phone_problem(mode, "setup", "setup hasn't been run",
                      "House Help isn't set up yet: run `hermes house-help setup`.")
        return False
    if not phone.connected():
        phone_problem(mode, "phone", "phone not connected",
                      "The house-help phone isn't connected (adb sees no phone). "
                      "Check its USB cable and that USB debugging is still on.")
        return False
    try:
        size = phone.screen_size()
    except phone.PhoneError as e:
        phone_problem(mode, "phone", str(e), f"The house-help phone can't be read: {e}")
        return False
    if (int(dev.get("width") or 0), int(dev.get("height") or 0)) != size:
        phone_problem(mode, "phone-changed", "phone changed",
                      "The phone's screen size changed since setup. Run `hermes house-help setup` again.")
        return False
    meta = load("tracker.json", {})
    for k in ("phone", "phone-changed", "setup"):
        if meta.get("problems", {}).pop(k, None):
            log_change("Phone connected again" if k == "phone" else "Phone OK again", None, "problem")
    save("tracker.json", meta)
    return True


def watching() -> bool:
    """Any pending watch (any length)."""
    return any(w.get("active", True) for w in load("watches.json", []))


def watched_dates() -> dict[str, set[str]]:
    """App -> dates of pending watches at that app's own booking length (enabled apps only). A watch
    for another length is read at its own length instead (Run.watch_lengths), never at this one."""
    enabled = S.apps_enabled(core.ST)
    out: dict[str, set[str]] = {}
    for w in load("watches.json", []):
        if not w.get("active", True):
            continue
        for app in (w.get("apps") or enabled):
            if app in enabled and int(w.get("length") or S.length(core.ST, app) or 0) == S.length(core.ST, app):
                out.setdefault(app, set()).add(w["date"])
    return out


def near_visits() -> list[dict]:
    """Bookings in their tracking window, for the apps this user has configured."""
    enabled = S.apps_enabled(core.ST)
    return [b for b in active_bookings() if b["app"] in enabled and in_visit_window(b, now())]


def visit_read_due() -> bool:
    last = parse_iso(load("tracker.json", {}).get("last_visit_read_at"))
    return bool(near_visits()) and (not last or now() - last >= visit_every() - timedelta(minutes=1))


def read_status(run: Run, visits: list[dict], apps_to_read, wallets: bool = True) -> None:
    """Apps with a near visit first; the page is updated right after the visit read."""
    enabled = S.apps_enabled(core.ST)
    order = sorted((a for a in apps_to_read if a in enabled),
                   key=lambda a: (not any(b["app"] == a for b in visits), enabled.index(a)))
    for app in order:
        wanted = [b for b in visits if b["app"] == app]
        run.read_app(app, detail_for=wanted or None, wallet=wallets)
        if wanted:
            run.publish(visit_read=True)
    run.finish(set(order))


def run_status(mode: str, visits: list[dict], only_apps=None, wallets: bool = True) -> bool:
    """Wallets + bookings (+ near-visit details). Caller holds the data lock."""
    with open(phone.lock_file(), "w") as pl:
        fcntl.flock(pl, fcntl.LOCK_EX)
        if phone_claimed() and mode != "refresh":
            return False  # the agent started a booking meanwhile; don't touch the phone under it
        run = Run(mode)
        enabled = S.apps_enabled(core.ST)
        read_status(run, visits, [a for a in (only_apps or enabled) if a in enabled], wallets)
        phone.screen_off()
    return True


def mid_scan_visit_read() -> bool:
    """Called by the slot scan (which holds the phone) when a near visit is due a re-read. Takes
    the data lock only if it's free (a manual refresh holding it reads the visit itself)."""
    with open(core.DATA / DATA_LOCK, "w") as tl:
        try:
            fcntl.flock(tl, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        visits = near_visits()
        if not visits:
            return False
        read_status(Run("tick"), visits, sorted({b["app"] for b in visits}))
    return True


def run_slots(mode: str, only: dict[str, set[str]] | None = None) -> None:
    """Slot scan. Holds only the phone lock while scanning, then the data lock to save.
    `only` (app -> dates) limits it to those dates: the watch-only scan outside slot hours."""
    run = Run(mode)
    results: dict[str, tuple[int, list[dict]]] = {}
    extras: dict[tuple[str, int], list[dict]] = {}
    aborted = False
    with open(phone.lock_file(), "w") as pl:
        hold = PhoneHold(pl)
        try:
            hold.take()
            for app in S.apps_enabled(core.ST):
                L = S.length(core.ST, app)
                if not L:
                    run.problems[f"{app}-slots"] = "booking length not set — run `hermes house-help setup`"
                    continue
                dates = None if only is None else only.get(app)
                if only is not None and not dates:
                    continue
                days = run.scan_slots(app, hold.between_dates, L, dates)
                if days is not None:
                    results[app] = (L, days)
            for (app, L), dates in run.watch_lengths().items():  # watches for another length
                days = run.scan_slots(app, hold.between_dates, L, dates, key=f"{app}-watch")
                if days is not None:
                    extras[(app, L)] = days
        except SlotScanAborted:
            aborted = True
        if hold.held:
            phone.screen_off()
    with open(core.DATA / DATA_LOCK, "w") as tl:
        fcntl.flock(tl, fcntl.LOCK_EX)
        run.finish_slots(results, extras, aborted, hold.paused, watch_only=only is not None)


def run_tick() -> int:
    """The scheduled job. What it does depends on when it runs."""
    retry = bool(load("tracker.json", {}).get("retry_full"))  # the last slot-refresh run failed
    at = now()
    full = core.is_slot_time(at) or retry
    watch_only = not full and core.is_watch_time(at, watching())  # only the watched dates
    slots = full or watch_only
    visits = near_visits() if slots or core.is_bookings_time(at) else []
    if (not slots and not visits) or phone_claimed():
        return 0  # nothing near (no phone use), or the agent is mid-booking: the next run picks up
    CURRENT["full"] = slots
    if not slots:
        signal.alarm(VISIT_ONLY_LIMIT_S)  # a visit read is ~1 min; don't let it block the next run
    start_fetch("tick")
    with open(core.DATA / DATA_LOCK, "w") as tl:
        fcntl.flock(tl, fcntl.LOCK_EX)
        if retry:
            meta = load("tracker.json", {})
            meta.pop("retry_full", None)
            save("tracker.json", meta)
        if not phone_ready("tick"):
            return 0
        visits = near_visits()
        if not slots and not visits:
            return 0
        # A watch run reads the bookings list in both apps (a booking in either app settles a
        # watch) but skips the wallets; the hourly refresh reads those.
        run_status("tick", visits, None if slots else sorted({b["app"] for b in visits}), wallets=not watch_only)
    if slots:
        run_slots("slots", only=watched_dates() if watch_only else None)
    CURRENT["worked"] = True
    return 0


def main(mode: str, *flags: str) -> int:
    if mode == "export":
        export()
        return 0
    if mode == "tick":
        return run_tick()
    start_fetch(mode)
    if mode == "slots":
        with open(core.DATA / DATA_LOCK, "w") as tl:
            fcntl.flock(tl, fcntl.LOCK_EX)
            ok = phone_ready(mode)
        if ok:
            CURRENT["full"] = True
            run_slots("slots")
            CURRENT["worked"] = True
        return 0
    with open(core.DATA / DATA_LOCK, "w") as tl:
        fcntl.flock(tl, fcntl.LOCK_EX)
        if not phone_ready(mode):
            return 0
        run_status(mode, near_visits())
    CURRENT["full"] = "--slots" in flags
    if CURRENT["full"]:
        run_slots("slots")
    CURRENT["worked"] = True
    return 0


# -- failures ------------------------------------------------------------------------------------
# A run that crashes or hangs cleans up after itself, shows the failure on the page, tells the chat
# once (not again while the same error repeats), and is retried: a failed full-scan run is redone
# at the next tick (once); visit reads retry every tick anyway. "Checks working again" goes to the
# page's change log, not the chat. If even this handler fails, the script exits non-zero and
# cron's own failure notice reaches the chat.

RUN_LIMIT_S = 25 * 60
VISIT_ONLY_LIMIT_S = 8 * 60
# full: includes the slot scan; worked: ran to the end; fetched: used (or tried to use) the phone
CURRENT = {"full": False, "worked": False, "fetched": False}


class RunTimeout(BaseException):
    """BaseException on purpose: the per-app readers catch Exception to carry on with the other
    app, and a time limit or a kill must not be swallowed there."""


def _data_lock(f, wait_s: float = 30) -> None:
    """Best effort: the failure handlers mustn't hang on a lock, so write anyway after wait_s."""
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            time.sleep(1)


def recovered() -> None:
    """A run that went to the end clears a recorded failure it covers (a full run clears any; a
    visit-only run clears only a visit-only failure, so a failing slot scan isn't masked)."""
    with open(core.DATA / DATA_LOCK, "w") as tl:
        _data_lock(tl)
        meta = load("tracker.json", {})
        crash = meta.get("crash")
        if not crash or (crash.get("full") and not CURRENT["full"]):
            return
        meta.pop("crash")
        save("tracker.json", meta)
        log_change(f"Checks working again (failing since {parse_iso(crash['since']):%-I:%M %p})", None, "problem")
        export()


def _on_alarm(signum, frame):
    raise RunTimeout("the check took too long and was stopped (phone or app stuck?)")


def _on_term(signum, frame):
    raise RunTimeout("the check was stopped from outside (SIGTERM)")


def _quietly(fn, *args, **kw):
    try:
        fn(*args, **kw)
    except Exception:
        pass


def crashed(mode: str, exc: BaseException) -> None:
    with open(core.DATA / "tracker-error.log", "a") as f:
        f.write(f"{iso(now())} {mode} CRASH\n{traceback.format_exc()}\n")
    _quietly(phone.adb, "shell", "input", "keyevent", "KEYCODE_HOME", timeout=10)
    if core.ST.get("screen_off", True):
        _quietly(phone.adb, "shell", "input", "keyevent", "KEYCODE_SLEEP", timeout=10)
    err = str(exc) if isinstance(exc, (RunTimeout, phone.PhoneError)) else f"{type(exc).__name__}: {exc}"[:200]
    sig = f"{type(exc).__name__}:{str(exc)[:60]}"
    with open(core.DATA / DATA_LOCK, "w") as tl:
        _data_lock(tl)
        meta = load("tracker.json", {})
        prev = meta.get("crash")
        retry = mode == "tick" and CURRENT["full"] and not prev  # first failure of a full-scan run
        meta["crash"] = {"at": iso(now()), "mode": mode, "error": err, "sig": sig,
                         "full": CURRENT["full"] or bool(prev and prev.get("full")),
                         "since": (prev or {}).get("since") or iso(now())}
        if retry:
            meta["retry_full"] = True
        meta["last_check"] = {"at": iso(now()), "mode": mode, "ok": False, "problems": [f"check failed — {err}"]}
        save("tracker.json", meta)
        log_change(f"Check failed: {err}", None, "problem")
        export()
    if not prev or prev.get("sig") != sig:
        nxt = "at the next check" if mode == "tick" else "on the next scheduled check"
        print(f"House help check failed at {now():%-I:%M %p}: {err}. The page still shows the last "
              f"good data; it will retry {nxt}.", flush=True)


FETCH_MARK = "fetch-running.json"


def start_fetch(mode: str) -> None:
    """The page shows "Data fetch in progress" (and hides updated/next) from here to end_fetch."""
    CURRENT["fetched"] = True
    save(FETCH_MARK, {"since": iso(now()), "mode": mode})
    export()


def end_fetch() -> None:
    """Once per run that fetched, after success or failure: record when it finished and what went
    wrong (the page's "Updated" time and error line), then clear the in-progress marker."""
    with open(core.DATA / DATA_LOCK, "w") as tl:
        _data_lock(tl)
        meta = load("tracker.json", {})
        problems = [f"{problem_label(k)}: {v}" for k, v in (meta.get("problems") or {}).items()]
        if meta.get("crash"):
            problems.insert(0, f"check failed — {meta['crash']['error']}")
        meta["last_fetch"] = {"at": iso(now()), "ok": not problems, "problems": problems}
        save("tracker.json", meta)
        (core.DATA / FETCH_MARK).unlink(missing_ok=True)
        export()


def guarded(mode: str, *flags: str) -> int:
    signal.signal(signal.SIGALRM, _on_alarm)
    signal.signal(signal.SIGTERM, _on_term)
    signal.alarm(RUN_LIMIT_S if mode != "export" else 0)
    rc = 0
    try:
        rc = main(mode, *flags)
    except (Exception, RunTimeout) as exc:  # noqa: BLE001 - every failure is handled the same way
        signal.alarm(0)
        crashed(mode, exc)
    else:
        signal.alarm(0)
        if CURRENT["worked"]:
            recovered()
    finally:
        signal.alarm(0)
    if CURRENT["fetched"]:
        end_fetch()
    if core.ST.get("trmnl_webhook_url"):  # the check is done: update the TRMNL screen if anything changed
        from . import trmnl
        result = trmnl.safe_push()
        if result.startswith(("TRMNL: not sent", "TRMNL: couldn't")):
            with open(core.DATA / "tracker-error.log", "a") as f:
                f.write(f"{iso(now())} {result}\n")
    return rc