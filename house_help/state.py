"""The agent's state commands (no phone access; the scheduled check does the reading).

status, slots, watch add|list|stop|keep, approval add|list|clear, booked, claim, release.
Every change rewrites the status page.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from . import core
from . import settings as S
from .core import (APP_NAMES, active_bookings, booking_text, day_label, iso, load, log_change, mins, now,
                   parse_iso, save, time_label)


def ago(s: str | None) -> str:
    t = parse_iso(s)
    if not t:
        return "never"
    m = int((now() - t).total_seconds() // 60)
    return f"{m} min ago" if m < 90 else f"{m // 60} h ago" if m < 2880 else f"{m // 1440} days ago"


def status() -> str:
    out = []
    meta = load("tracker.json", {})
    last = meta.get("last_check") or {}
    probs = "" if last.get("ok", True) else " — problems: " + "; ".join(last.get("problems", []))
    out.append(f"Last check: {ago(last.get('at'))} ({last.get('mode', '-')}){probs}")
    enabled = S.apps_enabled(core.ST)
    out.append("Apps: " + "; ".join(
        f"{APP_NAMES[a]} {S.length(core.ST, a)} min" if a in enabled else f"{APP_NAMES[a]} not configured"
        for a in S.APPS))
    for app, w in load("wallets.json", {}).items():
        if app in enabled and w.get("balance") is not None:
            out.append(f"Wallet {APP_NAMES[app]}: ₹{w['balance']:g}, read {ago(w.get('at'))}")
    bookings = [b for b in active_bookings() if b["app"] in enabled]
    out.append("Upcoming:" if bookings else "Upcoming: none")
    for b in bookings:
        otp_label, otp = core.current_otp(b)
        extra = " · ".join(x for x in (f"{otp_label} {otp}" if otp else "OTP not yet",
                                       b.get("expert"), b.get("status")) if x)
        out.append(f"• {booking_text(b)} · {extra}")
    for w in load("watches.json", []):
        if w.get("active", True):
            L = f" · {w['length']} min" if w.get("length") else ""
            out.append(f"Watching {w['id']}: {day_label(date.fromisoformat(w['date']))} {time_label(w['time'])} "
                       f"±{w.get('window', 0)} min{L} — {w.get('status_text', 'not checked yet')} "
                       f"(checked {ago(w.get('last_checked'))})")
    for a in load("approvals.json", []):
        out.append(f"Waiting for {S.owner(core.ST)} {a['id']}: {a['text']} (asked {ago(a.get('asked_at'))})")
    return "\n".join(out)


def preferred_pick(d: dict, app: str | None = None) -> tuple[str, str] | None:
    """The default slot for "book <day>" with no time: the earliest open start inside
    `preferred_slots` on the first-choice app, else on the other app. With `app` (the user named
    one), that app only. None when the setting is empty or nothing in the window is open."""
    if not core.ST.get("preferred_slots"):
        return None
    lo, hi = S.parse_window(core.ST["preferred_slots"])
    enabled = [a for a in S.apps_enabled(core.ST) if app in (None, a)]
    first = core.ST.get("first_choice", "pronto")
    for a in sorted(enabled, key=lambda x: x != first):
        inside = sorted(t for t in ((d.get(a) or {}).get("times") or []) if lo <= t < hi)
        if inside:
            return a, inside[0]
    return None


def slots(day: str | None = None, app: str | None = None) -> str:
    """Saved open slots. With `app`, the default pick is for that app only (the user named it)."""
    s = load("slots.json", {})
    out = [f"Scanned {ago(s.get('scanned_at'))}"]
    pref = core.ST.get("preferred_slots")
    for d in s.get("days", []):
        if day and d["date"] != day:
            continue
        for a in S.apps_enabled(core.ST):
            info = d.get(a)
            if info is None:
                continue
            times = ", ".join(time_label(t) for t in info.get("times") or []) or (info.get("note") or "none")
            price = f" · ₹{info['price']:g}" if info.get("price") else ""
            length = f" {info['minutes']} min" if info.get("minutes") else ""
            out.append(f"{d['label']} · {APP_NAMES[a]}{length}: {times}{price}")
        if pref:
            lo, hi = S.parse_window(pref)
            pick = preferred_pick(d, app)
            window = f"{time_label(lo)}–{time_label(hi)}" + (f", {APP_NAMES[app]} only" if app else "")
            out.append(f"{d['label']} · default pick ({window}): "
                       + (f"{APP_NAMES[pick[0]]} {time_label(pick[1])}" if pick else "none open in that window"))
    return "\n".join(out)


def watch_add(day: str, at: str, window: int | None, apps: list[str] | None, length: int | None,
              max_price: int | None) -> str:
    watches = load("watches.json", [])
    d = date.fromisoformat(day).isoformat()
    t = datetime.strptime(at, "%H:%M").strftime("%H:%M")
    window = int(core.ST.get("watch_window", 60)) if window is None else window
    # Several watches a day are fine (morning and evening) as long as their windows don't overlap.
    dup = [w for w in watches if w.get("active", True) and w["date"] == d
           and abs(mins(w["time"]) - mins(t)) <= window + int(w.get("window", 0))]
    if dup:
        return (f"ALREADY WATCHING {dup[0]['id']}: {day_label(date.fromisoformat(d))} {time_label(dup[0]['time'])} "
                f"(±{dup[0].get('window', 0)} min) overlaps this one")
    day_bookings = [b for b in active_bookings() if b["date"] == d]
    hit = [b for b in day_bookings if b.get("start") and abs(mins(b["start"]) - mins(t)) <= window]
    if hit:
        return f"ALREADY BOOKED: {booking_text(hit[0])} is inside that window"
    apps = apps or S.apps_enabled(core.ST)
    bad = [a for a in apps if a not in S.APPS]
    if bad:
        raise ValueError(f"unknown app(s): {', '.join(bad)}")
    if length:
        offered = [a for a in apps if core.length_label(a, length)]
        if not offered:
            raise ValueError(f"neither app offers {length} minutes")
        apps = offered
    wid = f"w{len(watches) + 1}"
    # Bookings already on that day are the user's known visits: setting the watch was their OK for a
    # second visit, so these never pause or end it.
    w = {"id": wid, "date": d, "time": t, "window": window, "apps": apps, "asked_at": iso(now()),
         "active": True, "status_text": "not checked yet", "existing": [b["id"] for b in day_bookings]}
    if length:
        w["length"] = length
    if max_price:
        w["max_price"] = max_price
    watches.append(w)
    save("watches.json", watches)
    log_change(f"Watching {day_label(date.fromisoformat(d))} {time_label(t)} (±{window} min)", None, "watch")
    return f"Added {wid}: {watch_terms(w)}" + (
        f" (that day already has {len(day_bookings)} visit(s); this is a second visit)" if day_bookings else "")


def watch_terms(w: dict) -> str:
    """The watch's terms in words, for the agent to repeat to the user: which apps (so a watch
    meant for one app can't silently cover the other), time, length and the price it books at."""
    apps = w["apps"]
    who = f"{APP_NAMES[apps[0]]} only" if len(apps) == 1 else " or ".join(APP_NAMES[a] for a in apps)
    when = f"{day_label(date.fromisoformat(w['date']))} {time_label(w['time'])}"
    when += " exactly" if not w.get("window") else f" (±{w['window']} min)"
    lengths = {a: int(w.get("length") or S.length(core.ST, a) or 0) for a in apps}
    length = (f"{lengths[apps[0]]} min" if len(set(lengths.values())) == 1
              else ", ".join(f"{APP_NAMES[a]} {m} min" for a, m in lengths.items()))
    caps = {}
    for a in apps:  # the same rule as the scheduled check (tracker.Run.check_watches)
        if w.get("max_price"):
            caps[a] = int(w["max_price"])
        elif lengths[a] == S.length(core.ST, a):
            caps[a] = S.cap(core.ST, a)
        else:
            caps[a] = 0
    if len(set(caps.values())) == 1:
        c = caps[apps[0]]
        price = f"books on its own up to ₹{c}" if c > 0 else "no price limit set, so it asks before booking"
    else:
        price = "; ".join(f"{APP_NAMES[a]}: " + (f"books on its own up to ₹{c}" if c > 0 else "asks before booking")
                          for a, c in caps.items())
    hours = ""
    if not core.ST.get("watch_outside_slot_hours") and not all(
            core.in_slot_hours(datetime(2000, 1, 1, h)) for h in range(24)):
        a, b = int(core.ST.get("slots_from", 0)), int(core.ST.get("slots_until", 24))
        hours = f" · checked only {_hour(a)}–{_hour(b)}"
    return f"{who} · {when} · {length} · {price}{hours}"


def _hour(h: int) -> str:
    h %= 24
    return "midnight" if h == 0 else "noon" if h == 12 else f"{h} AM" if h < 12 else f"{h - 12} PM"


def watch_keep(key: str) -> str:
    """The user still wants a watch that paused because they booked another visit that day."""
    watches = load("watches.json", [])
    ids = {b["id"] for b in active_bookings()}
    hit = [w for w in watches if w.get("active", True) and w.get("hold") and key in (w["id"], w["date"])]
    for w in hit:
        day_ids = {b["id"] for b in active_bookings() if b["date"] == w["date"]}
        w["existing"] = sorted(set(w.get("existing", [])) & ids | day_ids)
        w.pop("hold", None)
        w["status_text"] = "watching again (second visit OK)"
        log_change(f"Still watching {day_label(date.fromisoformat(w['date']))} {time_label(w['time'])}", None, "watch")
    save("watches.json", watches)
    done = {w["id"] for w in hit}
    save("approvals.json", [a for a in load("approvals.json", []) if a.get("watch_id") not in done])
    return f"Kept {len(hit)}" if hit else "NO PAUSED WATCH matches that"


def watch_stop(key: str) -> str:
    watches = load("watches.json", [])
    hit = [w for w in watches if w.get("active", True) and key in ("all", w["id"], w["date"])]
    for w in hit:
        w.update(active=False, status_text="stopped", ended_at=iso(now()))
        log_change(f"Stopped watching {day_label(date.fromisoformat(w['date']))} {time_label(w['time'])}", None, "watch")
    save("watches.json", watches)
    ids = {w["id"] for w in hit}
    save("approvals.json", [a for a in load("approvals.json", []) if a.get("watch_id") not in ids])
    return f"Stopped {len(hit)}"


def watch_list() -> str:
    lines = []
    for w in load("watches.json", []):
        if w.get("active", True):
            L = f" {w['length']}min" if w.get("length") else ""
            lines.append(f"{w['id']} {w['date']} {w['time']} ±{w.get('window', 0)}{L} {','.join(w.get('apps', []))}: "
                         f"{w.get('status_text')}{' [PAUSED: waiting for the user]' if w.get('hold') else ''}")
    return "\n".join(lines) or "Not watching any day."


def approval_add(text: str, day: str | None, kind: str, short: str | None = None) -> str:
    items = load("approvals.json", [])
    aid = f"a{int(now().timestamp())}"
    items.append({"id": aid, "kind": kind, "date": day, "text": text, "asked_at": iso(now()), "slot_open": True})
    if short:
        items[-1]["short"] = short
    save("approvals.json", items)
    return f"Added {aid}"


def approval_clear(key: str) -> str:
    items = [a for a in load("approvals.json", []) if key not in ("all", a["id"])]
    save("approvals.json", items)
    return "Cleared"


def approval_list() -> str:
    return "\n".join(f"{a['id']}: {a['text']}" for a in load("approvals.json", [])) or "Nothing waiting."


def booked(app: str, day: str, at: str, minutes: int, price: float | None, otp: str | None) -> str:
    app = app.lower()
    if app not in S.APPS:
        raise ValueError(f"app must be one of {', '.join(S.APPS)}")
    date.fromisoformat(day)
    datetime.strptime(at, "%H:%M")
    bookings = load("bookings.json", {})
    bid = f"{app}-{day}-{at.replace(':', '')}"
    b = {"id": bid, "app": app, "date": day, "start": at, "original_start": at, "minutes": minutes,
         "service": core.SERVICE[app], "status": "Booked", "otp": otp, "expert": None, "price": price,
         "first_seen": iso(now()), "last_seen": iso(now()), "source": "agent", "ended": False}
    bookings[bid] = b
    save("bookings.json", bookings)
    log_change(f"Booked by the agent: {booking_text(b)}" + (f" · ₹{price:g}" if price else ""), app, "booking")
    return f"Recorded {bid}"


def claim(minutes: int = 20) -> str:
    save("phone-claim.json", {"until": iso(now() + timedelta(minutes=minutes))})
    return f"Phone claimed for {minutes} min"


def release() -> str:
    save("phone-claim.json", {})
    return "Phone released"