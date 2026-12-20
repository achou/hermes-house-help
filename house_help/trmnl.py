"""TRMNL e-ink screen: turn House Help's data into display-ready text for the templates in the
repo's `trmnl/` folder, and push it to the user's TRMNL private plugin (Webhook strategy) when it
changes.

Pushes are event-based: the end of every scheduled check, and the agent's commands that change
what the screen shows (booked, watch, approval, set). Nothing polls. TRMNL accepts 12 pushes an
hour per plugin (5 KB each), so a push within 5 minutes of the last one waits for the next event
(at the latest the next scheduled check). The templates do no logic beyond layout: every string
(times folded into ranges, "Today"/"Tomorrow", the quadrant's lines) is made here, so it's tested.
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

from . import core, state
from . import settings as S
from .core import (APP_NAMES, active_bookings, day_label, end_dt, iso, load, now, parse_iso, save, start_dt, time_label)

LIMIT = 5 * 1024                 # TRMNL's stored-data limit (10 KB with TRMNL+)
MIN_GAP = timedelta(minutes=5)   # 12 pushes an hour
TEMPLATES = Path(__file__).resolve().parent.parent / "trmnl"
TEMPLATE_FILES = ("settings.yml", "shared.liquid", "full.liquid", "half_horizontal.liquid",
                  "half_vertical.liquid", "quadrant.liquid")
NOT_GLYPHS = re.compile("[\u2600-\u27bf\ufe0f\U0001f000-\U0001ffff]")  # emoji/symbols e-ink fonts lack


# -- time text -----------------------------------------------------------------------------------

def _m(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:5])


def _clock(m: int, suffix: bool = True) -> str:
    """690 -> '11:30 AM'; 540 -> '9 AM'; suffix=False -> '9'."""
    h, mi = divmod(m % 1440, 60)
    out = f"{(h % 12) or 12}" + (f":{mi:02d}" if mi else "")
    return f"{out} {'AM' if h < 12 else 'PM'}" if suffix else out


def _span(a: int, b: int) -> str:
    """Start-time span: '8:30–9 AM', '11:30 AM–1 PM', or one time."""
    if a == b:
        return _clock(a)
    if (a < 720) == (b < 720):
        return f"{_clock(a, False)}–{_clock(b)}"
    return f"{_clock(a)}–{_clock(b)}"


def _step(ms: list[int]) -> int:
    """The apps' slot step (15 or 30 min). Times further apart than 30 min are never one run."""
    diffs = [b - a for a, b in zip(ms, ms[1:]) if b > a]
    return min(min(diffs), 30) if diffs else 15


def runs(times: list[str]) -> list[tuple[int, int]]:
    """Consecutive start times (at the apps' own step, usually 15 or 30 min) folded into spans."""
    ms = sorted({_m(t) for t in times})
    if not ms:
        return []
    step = _step(ms)
    out, start, prev = [], ms[0], ms[0]
    for m in ms[1:]:
        if m - prev != step:
            out.append((start, prev))
            start = m
        prev = m
    out.append((start, prev))
    return out


PARTS = (("morning", 0, 720), ("afternoon", 720, 1020), ("evening", 1020, 1440))
LIST_MAX = 5  # up to this many start times are listed one by one


# One line of the full view's slot rows: about 50 characters fit on both TRMNL X and OG (measured on
# the renders); 48 leaves room for the highlighted pick's padding.
FULL_CHARS = 48


def _suffix(m: int) -> str:
    return " AM" if m < 720 else " PM"


def _list_tokens(ms: list[int], pick: int | None) -> list[tuple[str, bool]]:
    """[780, 810, 900] -> '1, 1:30, 3 PM'; AM and PM each get their suffix once."""
    toks: list[tuple[str, bool]] = []
    for group in ([m for m in ms if m < 720], [m for m in ms if m >= 720]):
        for i, m in enumerate(group):
            if toks:
                toks.append((", ", False))
            toks.append((_clock(m, False), m == pick))
            if i == len(group) - 1:
                toks.append((_suffix(m), False))
    return toks


def _split_at(rs: list[tuple[int, int]], pick: int | None, step: int) -> list[tuple[int, int]]:
    """Split the run holding the pick so the pick starts a run ('1–4 PM' -> '1–1:45, 2–4 PM')."""
    out = []
    for a, b in rs:
        if pick is not None and a < pick <= b:
            out += [(a, pick - step), (pick, b)]
        else:
            out.append((a, b))
    return out


def _span_tokens(rs: list[tuple[int, int]], pick: int | None) -> list[tuple[str, bool]]:
    """[(510, 540), (600, 660), (780, 960)] -> '8:30–9, 10–11 AM, 1–4 PM': AM/PM once per run."""
    toks: list[tuple[str, bool]] = []
    for i, (a, b) in enumerate(rs):
        last_of_half = i == len(rs) - 1 or (rs[i + 1][0] < 720) != (b < 720)
        if toks:
            toks.append((", ", False))
        toks.append((_clock(a, False), a == pick))
        if (a < 720) != (b < 720):  # crosses noon: '9:45 AM–7 PM'
            toks.append((f"{_suffix(a)}–{_clock(b)}", False))
        else:
            toks.append(((f"–{_clock(b, False)}" if b != a else "") + (_suffix(b) if last_of_half else ""), False))
    return toks


def _part_tokens(ms: list[int], pick: int | None, step: int, split: bool = True) -> list[tuple[str, bool]]:
    """A scattered day, one range per part of the day: '8:30–11 AM, 1–4, 5:15–7 PM, some gaps'."""
    rs = []
    for _name, lo, hi in PARTS:
        inside = [m for m in ms if lo <= m < hi]
        if inside:
            rs.append((inside[0], inside[-1]))
    return _span_tokens(_split_at(rs, pick, step) if split else rs, pick if split else None) + [(", some gaps", False)]


def _text(toks: list[tuple[str, bool]]) -> str:
    return "".join(t for t, _ in toks)


def slots_line(times: list[str], pick: str | None = None, chars: int = FULL_CHARS) -> dict:
    """Open start times as text that fits one line, split around the preferred-time pick so the
    screen can highlight it: {"pre": "1–1:45, ", "pick": "2", "post": "–4 PM"}. A few times are listed
    ('1, 1:30, 3 PM'), else exact spans ('8:15–9:15, 9:45 AM–7 PM'), and if those are too long, one
    range per part of the day ('8:30–11 AM, 1–4, 5:15–7 PM, some gaps')."""
    ms = sorted({_m(t) for t in times})
    if not ms:
        return {"pre": "", "pick": "", "post": ""}
    p = _m(pick) if pick and _m(pick) in ms else None
    step = _step(ms)
    rs = runs(times)
    # The most exact wording that fits; the last resorts give up the highlight, then get cut.
    candidates = ([_list_tokens(ms, p)] if len(ms) <= LIST_MAX else []) + [
        _span_tokens(_split_at(rs, p, step), p), _part_tokens(ms, p, step), _part_tokens(ms, p, step, split=False),
        _part_tokens(ms, p, step, split=False)[:-1]]
    toks = next((c for c in candidates if len(_text(c)) <= chars), None)
    if toks is None:
        text = _text(candidates[-1])
        toks = [(text if len(text) <= chars + 3 else text[:chars + 2].rstrip(", ") + "…", False)]
    i = next((k for k, (_, marked) in enumerate(toks) if marked), None)
    if i is None:
        return {"pre": _text(toks), "pick": "", "post": ""}
    return {"pre": _text(toks[:i]), "pick": toks[i][0], "post": _text(toks[i + 1:])}


def slots_text(times: list[str], chars: int = FULL_CHARS) -> str:
    line = slots_line(times, None, chars)
    return line["pre"]


def list_text(ms: list[int]) -> str:
    return _text(_list_tokens(ms, None))


def when_text(times: list[str]) -> str:
    """Shortest form for the quadrant: exact for up to two spans, else 'all day' / 'morning and
    evening'."""
    rs = runs(times)
    if not rs:
        return ""
    ms = sorted({_m(t) for t in times})
    if len(ms) <= 4:
        return list_text(ms)
    if len(rs) <= 2:
        return ", ".join(_span(a, b) for a, b in rs)
    names = [n for n, lo, hi in PARTS if any(lo <= m < hi for m in ms)]
    return "all day" if len(names) == 3 else " and ".join(names)


def _rel(d: date, today: date) -> str:
    return "Today" if d == today else "Tomorrow" if d == today + timedelta(days=1) else d.strftime("%a")


def _at(stamp: str | None, today: date) -> str:
    t = parse_iso(stamp)
    if not t:
        return ""
    t = t.astimezone(core.TZ)
    label = time_label(t.strftime("%H:%M"))
    return label if t.date() == today else f"{t.strftime('%a')} {label}"


def _clean(text: str) -> str:
    text = NOT_GLYPHS.sub("", text or "").replace("(yes/no)", "")
    return re.sub(r"\s+", " ", text).strip()


# -- the payload ---------------------------------------------------------------------------------

def _visit(b: dict, at: datetime) -> dict:
    d = date.fromisoformat(b["date"])
    start = start_dt(b)
    minutes = b.get("minutes") or 60
    day = "Now" if start <= at <= end_dt(b) or core.in_progress(b) else _rel(d, at.date())
    running = bool(b.get("ends")) and core.in_progress(b)
    otp_label, otp = core.current_otp(b)
    time = time_label(b["ends"] if running else b["start"])
    when = day_label(d) if day in day_label(d) else f"{day}, {day_label(d)}"
    return {"day": day, "date": day_label(d), "time": time, "clock": time.split(" ")[0], "ampm": time.split(" ")[1],
            "time_note": "Ends at" if running else "Starts at", "state": "In progress" if day == "Now" else f"Next · {when}",
            "detail": " · ".join(x for x in (APP_NAMES[b["app"]], f"{minutes} min", _clean(b.get("expert") or "")) if x), "otp_label": otp_label, "app": APP_NAMES[b["app"]],
            "length": f"{minutes} min", "otp": str(otp or ""), "helper": _clean(b.get("expert") or ""),
            "status": _clean(b.get("status") or "")}


# The tracker's watch states, cut to fit one line of a quadrant.
# The question itself shows under "Waiting for you", so the status doesn't repeat it.
SHORT_STATUS = (("open but above price, waiting for you", "open above your price"),
                ("open but at other times, waiting for you", "other times open"),
                ("paused: another visit was booked that day, waiting for you", "paused: another visit that day"),
                ("slots not open yet", "not open yet"))


def _watch(w: dict) -> dict:
    st = core.ST
    apps = [a for a in (w.get("apps") or S.apps_enabled(st))]
    who = f"{APP_NAMES[apps[0]]} only" if len(apps) == 1 else "either app"
    length = int(w.get("length") or S.length(st, apps[0]) or 0)
    size = f" · {length} min" if w.get("length") or len(apps) == 1 else ""
    if w.get("max_price"):
        price = f"up to ₹{int(w['max_price'])}"
    elif all(length == S.length(st, a) and S.cap(st, a) > 0 for a in apps):
        caps = {S.cap(st, a) for a in apps}
        price = f"up to ₹{max(caps)}"
    else:
        price = "asks first"
    exact = "exactly" if not w.get("window") else f"±{w['window']} min"
    d = date.fromisoformat(w["date"])
    status = _clean(w.get("status_text") or "not checked yet")
    for long, short in SHORT_STATUS:
        status = status.replace(long, short)
    if w.get("hold"):
        status = "paused"
    return {"when": f"{day_label(d)}, {time_label(w['time'])}", "short": f"{d.strftime('%a')} {_clock(_m(w['time']))}",
            "terms": f"{who[:1].upper()}{who[1:]} · {exact}{size} · {price}", "status": status}


CONFIRM_LINE = re.compile(r"^(Pronto|Snabbit) · (\w{3}) \d{1,2} \w{3}, (\d{1,2}:\d{2} [AP]M) · \d+ min · (₹[\d,.]+)")


def short_need(a: dict) -> str:
    """One short line for a question waiting for the user: the agent's own `--short`, else the
    usual confirmation line boiled down ('Book Pronto Sat 3:00 PM? ₹115'), else its first sentence."""
    if a.get("short"):
        return _clean(a["short"])[:70]
    text = _clean(a.get("text", ""))
    m = CONFIRM_LINE.match(text)
    if m:
        return f"Book {m[1]} {m[2]} {m[3]}? {m[4]}"
    text = re.sub(r"\s*\([^)]*\)", "", text)
    first = re.split(r"(?<=[.?!])\s", text, maxsplit=1)[0].rstrip(".")
    return first if len(first) <= 70 else first[:69].rstrip() + "…"


def payload() -> dict:
    """Everything the four TRMNL layouts show, as display-ready strings."""
    st = core.ST
    at = now()
    today = at.date()
    enabled = S.apps_enabled(st)
    meta = load("tracker.json", {})
    bookings = [b for b in active_bookings() if b["app"] in enabled]
    visits = [_visit(b, at) for b in bookings]

    problem = ""
    if meta.get("crash"):
        problem = f"Checks failing since {_at(meta['crash'].get('since'), today)}"
    elif meta.get("last_check") and not meta["last_check"].get("ok", True):
        probs = "; ".join(meta["last_check"].get("problems") or [])
        problem = _clean(f"Last check had a problem: {probs}")[:140]

    wallets = []
    for a, w in load("wallets.json", {}).items():
        if a in enabled and w.get("balance") is not None:
            wallets.append({"app": APP_NAMES[a], "balance": f"₹{w['balance']:.0f}", "low": bool(w.get("low"))})

    pref_window = ""
    if st.get("preferred_slots"):
        try:
            lo, hi = S.parse_window(st["preferred_slots"])
            pref_window = _span(_m(lo), _m(hi))
        except S.SettingError:
            pref_window = ""

    booked_on = {}
    for v, b in zip(visits, bookings):
        booked_on.setdefault(b["date"], f"Visit {_clock(_m(b['start']))}")

    days, pick = [], None
    for d in load("slots.json", {}).get("days", []):
        if d.get("date", "") < today.isoformat():
            continue
        dd = date.fromisoformat(d["date"])
        row = {"label": f"{dd.strftime('%a')} {dd.day} {dd.strftime('%b')}", "rel": _rel(dd, today),
               "visit": booked_on.get(d["date"], "")}
        p = state.preferred_pick(d) if pref_window else None
        for a in enabled:
            info = d.get(a) or {}
            row[a] = slots_line(info.get("times") or [], p[1] if p and p[0] == a else None)
            if not row[a]["pre"] and not row[a]["pick"]:
                row[a]["pre"] = _clean(info.get("note") or "nothing open").capitalize()
        if p and pick is None:
            pick = {"text": f"{APP_NAMES[p[0]]} · {dd.strftime('%a')} {time_label(p[1])}", "window": pref_window}
        days.append(row)
        if len(days) == 5:
            break

    # The quadrant's availability lines: each app across the next days.
    open_lines = []
    for a in enabled:
        bits, wds = [], []
        for d in load("slots.json", {}).get("days", []):
            if d.get("date", "") < today.isoformat():
                continue
            t = when_text((d.get(a) or {}).get("times") or [])
            if t:
                wd = date.fromisoformat(d["date"]).strftime("%a")
                bits.append(f"{wd} {t}")
                wds.append(wd)
            if len(bits) == 3:
                break
        open_lines.append({"t": f"{APP_NAMES[a]}: " + ("; ".join(bits) if bits else "nothing open"),
                           "s": f"{APP_NAMES[a]}: " + (", ".join(wds) if wds else "nothing open")})

    prices = {}
    for d in load("slots.json", {}).get("days", []):
        for a in enabled:
            price = (d.get(a) or {}).get("price")
            if price and a not in prices and d.get("date", "") >= today.isoformat():
                prices[a] = f"₹{price:g}"
    cap_values = {S.cap(st, a) for a in enabled}
    if len(cap_values) == 1 and 0 not in cap_values:
        caps = f"up to ₹{cap_values.pop()}"
    else:
        caps = ", ".join(f"{APP_NAMES[a]} ₹{S.cap(st, a)}" if S.cap(st, a) else f"{APP_NAMES[a]} asks"
                         for a in enabled)
    setup = (f"Asks before paying ({caps})" if st.get("confirm_before_paying", True)
             else f"Books without asking {caps}")
    return {
        "v": 1,
        "checked": _at((meta.get("last_check") or {}).get("at"), today),
        "next_check": _at(meta.get("next_check_by"), today),
        "problem": problem,
        "setup": setup,
        "next": visits[0] if visits else None,
        "later": visits[1:4],
        "needs": [{"text": short_need(x)} for x in load("approvals.json", [])][:3],
        "watches": [_watch(w) for w in load("watches.json", []) if w.get("active", True)][:3],
        "wallets": wallets,
        "apps": [{"key": a, "name": APP_NAMES[a], "length": f"{S.length(st, a)} min", "price": prices.get(a, "")}
                 for a in enabled],
        "days": days,
        "pick": pick,
        "open": open_lines,
    }


def body(data: dict | None = None) -> bytes:
    """The webhook body, trimmed to fit TRMNL's limit (the last days go first)."""
    data = dict(data or payload())

    def enc(d):
        return json.dumps({"merge_variables": d}, ensure_ascii=False, separators=(",", ":")).encode()

    out = enc(data)
    while len(out) > LIMIT and len(data.get("days") or []) > 2:
        data["days"] = data["days"][:-1]
        out = enc(data)
    return out


# -- pushing -------------------------------------------------------------------------------------

def push(force: bool = False) -> str:
    """Send the screen data if it changed. Never raises: returns one line for the log or the user."""
    url = (core.ST.get("trmnl_webhook_url") or "").strip()
    if not url:
        return "TRMNL: off (set trmnl_webhook_url to turn it on)"
    try:
        data = body()
    except Exception as e:  # noqa: BLE001 - a screen problem must never stop a check or a booking
        return f"TRMNL: couldn't build the screen data: {e}"
    digest = hashlib.sha256(data).hexdigest()
    rec = load("trmnl.json", {})
    if not force and rec.get("hash") == digest:
        return "TRMNL: no change"
    last = parse_iso(rec.get("pushed_at"))
    if not force and last and now() - last < MIN_GAP:
        rec["pending"] = True
        save("trmnl.json", rec)
        return "TRMNL: changed; sends with the next check (TRMNL takes 12 pushes an hour)"
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "house-help"})
    code, detail = None, ""
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            code = r.status
    except urllib.error.HTTPError as e:
        code, detail = e.code, e.read(200).decode("utf-8", "replace")
    except (urllib.error.URLError, OSError, ValueError) as e:
        detail = str(getattr(e, "reason", e))
    rec["tried_at"] = iso(now())
    if code and 200 <= code < 300:
        rec.update(hash=digest, pushed_at=iso(now()), bytes=len(data), pending=False, error=None)
        save("trmnl.json", rec)
        return f"TRMNL: sent ({len(data)} bytes)"
    if code == 429:
        rec["pushed_at"] = iso(now())  # back off for MIN_GAP
    rec.update(pending=True, error=f"{code or 'no answer'} {detail}".strip()[:200])
    save("trmnl.json", rec)
    return f"TRMNL: not sent: {rec['error']}"


def safe_push(force: bool = False) -> str:
    try:
        return push(force)
    except Exception as e:  # noqa: BLE001
        return f"TRMNL: {e}"


def status() -> str:
    url = (core.ST.get("trmnl_webhook_url") or "").strip()
    if not url:
        return "TRMNL: off (no trmnl_webhook_url)"
    rec = load("trmnl.json", {})
    out = [f"TRMNL: on ({mask(url)})"]
    if rec.get("pushed_at"):
        out.append(f"last sent {rec['pushed_at']} ({rec.get('bytes', '?')} bytes)")
    if rec.get("error"):
        out.append(f"last error: {rec['error']} at {rec.get('tried_at')}")
    if rec.get("pending"):
        out.append("a change is waiting for the next check")
    return "; ".join(out)


def mask(url: str) -> str:
    """The webhook URL is a write key for the screen: never print it whole."""
    url = (url or "").strip()
    return f"…{url[-6:]}" if len(url) > 6 else ("set" if url else "")


def export_zip(out_dir: Path) -> Path:
    """The TRMNL private-plugin ZIP (flat, settings.yml at the top) for Plugins → Private Plugin →
    Import new."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "house-help-trmnl.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name in TEMPLATE_FILES:
            z.write(TEMPLATES / name, name)
    return path