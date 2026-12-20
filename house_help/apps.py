"""Read-only readers for the Pronto and Snabbit apps on the phone (no booking, no paying).

Each reader returns plain dicts; the tracker decides what changed. Layouts were mapped with
Pronto 1.6.2 and Snabbit 5.9.0 on a 720x1650 phone with its animations off, which lets
`uiautomator dump` read every screen. Positions are scaled to the phone in use (phone.X/Y).
A screen that isn't recognised raises ReadError with what was on it, so the tracker reports
"something broke" instead of guessing.
"""
from __future__ import annotations

import re
import time

from . import core, phone
from .core import parse_clock, parse_day
from .phone import X, Y

TIME_RX = re.compile(r"^\d{1,2}:\d{2}\s*[ap]m$", re.I)
ENDS_RX = re.compile(r"\bends?\s+(?:at\s+|by\s+)?(\d{1,2}(?::\d{2})?\s*[ap]\.?m)", re.I)
MONEY_RX = re.compile(r"₹\s*([\d,]+(?:\.\d+)?)")
POPUP_RX = re.compile(r"^(Close Pass offer|Alright, got it|Not now|Maybe later|Skip|Close|Dismiss|Later)$", re.I)
LOGIN_RX = re.compile(r"(enter (your )?(mobile|phone)|log ?in|sign ?in|verify otp|get otp)", re.I)
SERVER_ERR_RX = re.compile(r"(facing some issue|could not load|request timed out|something went wrong)", re.I)
RETRY_RX = re.compile(r"^(retry|try again)$", re.I)
RATE_RX = re.compile(r"^Rate your experience$", re.I)


class ReadError(RuntimeError):
    pass


def tap(x: int, y: int, wait: float = 2.0) -> None:
    phone.tap(x, y)
    time.sleep(wait)


def back(wait: float = 1.5) -> None:
    phone.adb("shell", "input", "keyevent", "KEYCODE_BACK")
    time.sleep(wait)


def swipe(y1: int, y2: int, wait: float = 1.5) -> None:
    """Vertical swipe between two reference y positions (scaled), in the middle of the screen."""
    phone.swipe(X(360), Y(y1), X(360), Y(y2))
    time.sleep(wait)


def screen(tries: int = 3) -> list[dict]:
    nodes = phone.dump(tries)
    if nodes is None:
        raise ReadError("screen could not be read (animated screen; are the phone's animations off?)")
    return nodes


def find(nodes, rx, cls=None, clickable=None):
    rx = re.compile(rx, re.I) if isinstance(rx, str) else rx
    return [n for n in nodes if n["label"] and rx.search(n["label"])
            and (cls is None or n["cls"] == cls) and (clickable is None or n["click"] == clickable)]


STAR_X = (155, 258, 360, 462, 564)  # the five stars on the rating sheet (reference screen)
STAR_Y = 1421


def handle_rating(nodes) -> bool:
    """A 'Rate your experience' sheet after a visit: give the stars from the app's rating setting
    (`pronto_rating` / `snabbit_rating`), or skip. Never ticks 'add to favourites', never posts a
    public review. True if it acted."""
    if not find(nodes, RATE_RX):
        return False
    focus = phone.focus()
    app = next((a for a, pkg in core.PACKAGES.items() if pkg in focus), None)
    stars = core.ST.get(f"{app}_rating", "skip") if app else "skip"
    if stars != "skip":
        tap(X(STAR_X[int(stars) - 1]), Y(STAR_Y), wait=1.5)
        core.log_change(f"Rated a finished {core.APP_NAMES[app]} visit {stars} stars", app, "rating")
        sub = find(screen(), r"^Submit$")
        if sub:
            tap(sub[0]["x"], sub[0]["y"], wait=3)
            later = find(screen(), r"^Not now$")
            if later:
                tap(later[0]["x"], later[0]["y"])
            return True
    skip = find(nodes, r"^Skip$")
    if skip:
        tap(skip[0]["x"], skip[0]["y"])
        return True
    return False


def settle(nodes_fn=screen, rounds: int = 4) -> list[dict]:
    """Close pop-ups, answer rating sheets and press Retry on server errors until the screen is clean."""
    nodes = nodes_fn()
    for _ in range(rounds):
        if handle_rating(nodes):
            nodes = nodes_fn()
            continue
        pop = find(nodes, POPUP_RX, clickable=True) or find(nodes, POPUP_RX)
        err = find(nodes, SERVER_ERR_RX)
        retry = find(nodes, RETRY_RX)
        if pop:
            tap(pop[0]["x"], pop[0]["y"])
        elif err and retry:
            tap(retry[0]["x"], retry[0]["y"], wait=4)
        else:
            return nodes
        nodes = nodes_fn()
    return nodes


def labels(nodes) -> str:
    return " | ".join(n["label"] for n in nodes if n["label"])[:600]


def open_app(app: str) -> list[dict]:
    phone.wake()
    phone.ensure_animations_off()
    pkg = core.PACKAGES[app]
    phone.adb("shell", "am", "force-stop", pkg)
    phone.adb("shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(7)
    return settle()


def go_home() -> None:
    phone.adb("shell", "input", "keyevent", "KEYCODE_HOME")
    time.sleep(1)


HOME_MARKERS = {"snabbit": r"^Book a House Help$", "pronto": r"^(Schedule for Later|Get Instant Service)$"}


def app_home(app: str) -> list[dict]:
    """Back out to the app's home screen; reopen the app if Back left it."""
    for _ in range(4):
        if core.PACKAGES[app] not in phone.focus():
            return open_app(app)
        nodes = settle()
        if find(nodes, HOME_MARKERS[app]):
            return nodes
        back()
    return open_app(app)


def first_money(text: str) -> float | None:
    m = MONEY_RX.search(text)
    return float(m.group(1).replace(",", "")) if m else None


def booking_fields(text: str) -> dict:
    """Pull date/time/length/OTP out of a booking card or detail page's labels."""
    out: dict = {}
    d = parse_day(text.split("|")[0]) or parse_day(text)
    if d:
        out["date"] = d.isoformat()
    m = ENDS_RX.search(text)
    if m:  # a visit in progress: "Ends at 3:39 PM" is when it ends, not a new start time
        out["ends"] = parse_clock(m.group(1))
        text = text[:m.start()] + text[m.end():]
    t = parse_clock(text)
    if t:
        out["start"] = t
    m = re.search(r"(\d+(?:\.\d+)?)\s*(min|mins|hr|hrs|hour)", text, re.I)
    if m:
        v = float(m.group(1))
        out["minutes"] = int(v * 60) if m.group(2).lower().startswith("h") else int(v)
    m = re.search(r"OTP\D{0,12}(\d{4,6})\b", text, re.I)
    if m:
        out["otp"] = m.group(1)
    for key, code in split_otps(text).items():
        out.setdefault(key, code)
    return out


OTP_LABEL_RX = re.compile(r"\b(check-?\s?out|end(?:ing)?)?\s*OTP\b", re.I)


def split_otps(text: str) -> dict:
    """OTPs shown one digit per box (Snabbit: "Check-out OTP | Share with expert… | 3 | 8 | 3").
    A "Check-out"/"End" OTP is the code that ends a visit in progress: kept apart from the start OTP."""
    parts = [p.strip() for p in text.split("|")]
    out: dict = {}
    for i, p in enumerate(parts):
        m = OTP_LABEL_RX.search(p)
        if not m or LOGIN_RX.search(p):
            continue
        key = "checkout_otp" if m.group(1) else "otp"
        digits = ""
        for q in parts[i + 1:i + 8]:
            if re.fullmatch(r"\d", q):
                digits += q
            elif digits or OTP_LABEL_RX.search(q):
                break
        if 3 <= len(digits) <= 6 and key not in out:
            out[key] = digits
    return out


def top_chips(nodes) -> list[dict]:
    """The ₹ chips in the home screen's top bar, left to right. The first is the wallet; the rest
    (rewards, coins) are ignored."""
    chips = [n for n in nodes if n["y"] < Y(200) and MONEY_RX.fullmatch(n["label"].strip())]
    return sorted(chips, key=lambda n: n["x"])


def label_is(label: str, prefix: str) -> bool:
    """`label` names the length `prefix` ('1 hr' matches '1 hr, ₹209' but not '1.5 hr, ...')."""
    rest = label[len(prefix):] if label.startswith(prefix) else None
    return rest is not None and (rest == "" or rest[0] in " ,|")


def prices_after(label: str, prefix: str) -> list[float]:
    return [float(p.replace(",", "")) for p in re.findall(r"\d[\d,]*(?:\.\d+)?", label[len(prefix):])]


# ============================================================================== Snabbit

class Snabbit:
    app = "snabbit"

    def home(self) -> list[dict]:
        nodes = open_app(self.app)
        if not find(nodes, r"Book a House Help|My Bookings"):
            if find(nodes, LOGIN_RX):
                raise ReadError("Snabbit is logged out on the phone")
            raise ReadError(f"Snabbit home not recognised: {labels(nodes)}")
        return nodes

    def wallet(self, nodes) -> dict:
        chips = top_chips(nodes)
        if not chips:
            raise ReadError("Snabbit wallet chip not found on home")
        return {"balance": first_money(chips[0]["label"])}

    def bookings(self) -> list[dict]:
        nodes = screen()
        tab = find(nodes, r"^My Bookings$", clickable=True)
        if not tab:
            raise ReadError("Snabbit 'My Bookings' tab not found")
        tap(tab[0]["x"], tab[0]["y"], wait=3)
        nodes = settle()
        rx = re.compile(r"^(?P<day>[^|]+?),\s*(?P<time>\d{1,2}:\d{2}\s*[AP]M)\s*\|\s*(?P<min>\d+)\s*min\s*x\s*\d+\s*visits?"
                        r"\s*\|\s*(?P<service>[^|]+?)\s*\|\s*(?P<status>.+)$", re.I)
        out = []
        for n in nodes:
            m = rx.match(n["label"].strip())
            if not m:
                continue
            d = parse_day(m.group("day"))
            if not d:
                continue
            out.append({"app": self.app, "date": d.isoformat(), "start": parse_clock(m.group("time")),
                        "minutes": int(m.group("min")), "service": m.group("service").strip(),
                        "status": m.group("status").strip(), "raw": n["label"], "x": n["x"], "y": n["y"]})
        return out

    def detail(self, card: dict) -> dict:
        """Open a booking card from My Bookings, read it, screenshot it, come back."""
        tap(card["x"], card["y"], wait=3)
        nodes = settle()
        text = labels(nodes)
        info = booking_fields(text)
        info["detail"] = text
        info["screen"] = str(phone.shot("snabbit-booking"))
        back()
        return info

    def _open_schedule(self, nodes) -> list[dict]:
        sched = find(nodes, r"^Schedule\b", clickable=True)
        if not sched:
            raise ReadError("Snabbit 'Schedule' card not found")
        tap(sched[0]["x"], sched[0]["y"], wait=3)
        return settle()

    def _date_tabs(self, nodes) -> list[dict]:
        return [n for n in nodes if n["cls"] == "Button" and n["y"] < Y(300) and n["label"] and parse_day(n["label"])]

    def slots(self, pause=None, minutes: int = 60, dates: set[str] | None = None) -> list[dict]:
        """Open start times and price for one booking length, for every date on the Schedule screen
        (or only `dates`). pause() is called before each date."""
        prefix = core.length_label(self.app, minutes)
        if not prefix:
            raise ReadError(f"Snabbit has no {minutes}-minute option")
        tabs = self._date_tabs(self._open_schedule(screen()))
        if not tabs:
            raise ReadError(f"Snabbit schedule dates not recognised: {labels(screen())}")
        days = []
        for name, enabled in [(n["label"], n["enabled"]) for n in tabs]:
            d = parse_day(name)
            if dates is not None and d.isoformat() not in dates:
                continue
            entry = {"date": d.isoformat(), "minutes": minutes, "times": [], "price": None, "list_price": None, "note": None}
            if not enabled:
                entry["note"] = "sold out"
                days.append(entry)
                continue
            if pause and pause():
                phone.wake()
            nodes = self._open_schedule(app_home(self.app))
            tab = [n for n in nodes if n["label"] == name and n["y"] < Y(300)]
            if tab:
                tap(tab[0]["x"], tab[0]["y"], wait=3)
                entry.update(self._times_for_day(settle(), prefix))
                days.append(entry)
        app_home(self.app)
        return days

    def _length_button(self, nodes, prefix: str) -> dict | None:
        hit = [n for n in nodes if n["cls"] == "Button" and label_is(n["label"].strip(), prefix)]
        return hit[0] if hit else None

    def _times_for_day(self, nodes, prefix: str) -> dict:
        dur = self._length_button(nodes, prefix)
        if dur is None or "sold out" in dur["label"].lower():
            return {"note": "sold out"}
        prices = prices_after(dur["label"], prefix)
        tap(dur["x"], dur["y"])
        seen: dict[str, bool] = {}
        for _ in range(5):  # scroll to the top of the time list first
            swipe(900, 1400, wait=0.8)
        for _ in range(8):
            before = len(seen)
            for n in screen():
                lab = n["label"].strip()
                m = re.match(r"^(\d{1,2}:\d{2}\s*[AP]M)(\s*\|\s*Sold Out)?$", lab, re.I)
                if m and n["cls"] == "Button":
                    t = parse_clock(m.group(1))
                    seen[t] = seen.get(t, False) or (n["enabled"] and not m.group(2))
            if len(seen) == before:
                break
            swipe(1300, 950)
        times = sorted(t for t, ok in seen.items() if ok)
        return {"times": times, "price": prices[0] if prices else None,
                "list_price": prices[1] if len(prices) > 1 else None,
                "note": None if times else "sold out"}

    def length_check(self, minutes: int) -> dict:
        """Setup: is this length offered, and at what price? (Schedule screen, first date.)"""
        prefix = core.length_label(self.app, minutes)
        if not prefix:
            return {"offered": False, "seen": []}
        tabs = [n for n in self._date_tabs(self._open_schedule(screen())) if n["enabled"]]
        if not tabs:  # every date sold out: the lengths only show once a date is picked
            app_home(self.app)
            return {"offered": None, "seen": []}
        tap(tabs[0]["x"], tabs[0]["y"], wait=3)
        nodes = settle()
        btn = self._length_button(nodes, prefix)
        seen = [n["label"].split("|")[0].strip() for n in nodes
                if n["cls"] == "Button" and re.match(r"^\d+(\.\d+)?\s*(min|hrs?)\b", n["label"].strip())]
        out = {"offered": btn is not None, "seen": seen}
        if btn is not None:
            p = prices_after(btn["label"], prefix)
            out.update(price=p[0] if p else None, list_price=p[1] if len(p) > 1 else None,
                       sold_out="sold out" in btn["label"].lower())
        app_home(self.app)
        return out


# ============================================================================== Pronto

class Pronto:
    app = "pronto"

    def home(self) -> list[dict]:
        nodes = open_app(self.app)
        if not find(nodes, r"Schedule for Later|Get Instant Service"):
            if find(nodes, LOGIN_RX):
                raise ReadError("Pronto is logged out on the phone")
            raise ReadError(f"Pronto home not recognised: {labels(nodes)}")
        return nodes

    def wallet(self, nodes) -> dict:
        chips = top_chips(nodes)
        for _ in range(5):  # the top-bar chips load a few seconds after the rest of home; wait for both
            # so the leftmost one is really the wallet
            if len(chips) >= 2:
                break
            time.sleep(2)
            chips = top_chips(screen())
        if not chips:
            raise ReadError("Pronto Money chip not found on home")
        return {"balance": first_money(chips[0]["label"])}

    def _bookings_tab(self) -> list[dict]:
        nodes = screen()
        tab = [n for n in find(nodes, r"^Bookings$") if n["y"] > Y(1350) and n["click"]]
        if not tab:
            raise ReadError("Pronto 'Bookings' tab not found")
        tap(tab[0]["x"], tab[0]["y"], wait=3)
        for _ in range(8):  # the list loads after the tab bar
            nodes = settle()
            up = find(nodes, r"^Upcoming$", clickable=True)
            if up:
                break
            time.sleep(2)
        else:
            raise ReadError(f"Pronto bookings list didn't load: {labels(nodes)}")
        tap(up[0]["x"], up[0]["y"], wait=2.5)
        for _ in range(5):
            nodes = settle()
            if find(nodes, r"^No bookings found$") or len(find(nodes, r".", clickable=True)) > 8:
                break
            time.sleep(2)
        return nodes

    def bookings(self) -> list[dict]:
        nodes = self._bookings_tab()
        if find(nodes, r"^No bookings found$"):
            return []
        top = max((n["y"] for n in find(nodes, r"^Upcoming$")), default=Y(230))
        out = []
        for n in nodes:
            lab = n["label"]
            if not n["click"] or n["y"] <= top + Y(20) or n["y"] > Y(1440) or not lab:
                continue
            if re.search(r"bookings completed|See \d+ more|^(Home|Bookings|Money|Upcoming|Previous|Help)$", lab):
                continue
            f = booking_fields(lab)
            if "date" in f and "start" in f:
                out.append({"app": self.app, "service": core.SERVICE[self.app], "status": _status_word(lab),
                            "raw": lab, "x": n["x"], "y": n["y"], **f})
        if not out:
            raise ReadError(f"Pronto upcoming bookings not recognised: {labels(nodes)}")
        return out

    def detail(self, card: dict) -> dict:
        tap(card["x"], card["y"], wait=3)
        nodes = settle()
        text = labels(nodes)
        info = booking_fields(text)
        info["detail"] = text
        info["screen"] = str(phone.shot("pronto-booking"))
        back()
        return info

    def _schedule_dates(self) -> list[dict]:
        nodes = screen()
        btn = find(nodes, r"^Schedule for Later$", clickable=True)
        if not btn:
            raise ReadError("Pronto 'Schedule for Later' not found")
        tap(btn[0]["x"], btn[0]["y"], wait=3)
        nodes = settle()
        dates = [n for n in nodes if n["cls"] == "RadioButton" and n["y"] < Y(260) and parse_day(n["label"])]
        if not dates:
            raise ReadError(f"Pronto schedule screen not recognised: {labels(nodes)}")
        return dates

    def _length_radio(self, nodes, prefix: str) -> dict | None:
        hit = [n for n in nodes if n["cls"] == "RadioButton" and label_is(n["label"].strip(), prefix)]
        return hit[0] if hit else None

    def slots(self, pause=None, minutes: int = 30, dates: set[str] | None = None) -> list[dict]:
        """Open start times and price for one booking length, for every date on 'Schedule for
        later' (or only `dates`). pause() is called before each date; True means the phone was used
        meanwhile, so the schedule screen is opened again first."""
        prefix = core.length_label(self.app, minutes)
        if not prefix:
            raise ReadError(f"Pronto has no {minutes}-minute option")
        date_nodes = self._schedule_dates()
        days = []
        for dn in date_nodes:
            d = parse_day(dn["label"])
            if dates is not None and d.isoformat() not in dates:
                continue
            if pause and pause():
                phone.wake()
                app_home(self.app)
                again = {n["label"]: n for n in self._schedule_dates()}
                if dn["label"] not in again:
                    continue
                dn = again[dn["label"]]
            entry = {"date": d.isoformat(), "minutes": minutes, "times": [], "price": None, "list_price": None, "note": None}
            if not dn["enabled"]:
                entry["note"] = "fully booked"
                days.append(entry)
                continue
            tap(dn["x"], dn["y"])
            radio = self._length_radio(screen(), prefix)
            if radio is None:
                entry["note"] = f"no {prefix} option"
                days.append(entry)
                continue
            prices = [float(p.replace(",", "")) for p in MONEY_RX.findall(radio["label"])]
            entry["price"] = prices[0] if prices else None
            entry["list_price"] = prices[1] if len(prices) > 1 else None
            if not radio["selected"]:
                tap(radio["x"], radio["y"])
            times: set[str] = set()
            for period in ("Morning", "Afternoon", "Evening"):
                p = [n for n in screen() if n["label"] == period and n["click"]]
                if not p:
                    continue
                tap(p[0]["x"], p[0]["y"], wait=1.5)
                for n in screen():
                    if n["cls"] == "RadioButton" and TIME_RX.match(n["label"].strip()) and n["enabled"]:
                        times.add(parse_clock(n["label"]))
            entry["times"] = sorted(times)
            entry["note"] = None if times else "fully booked"
            days.append(entry)
        app_home(self.app)
        return days

    def length_check(self, minutes: int) -> dict:
        """Setup: is this length offered, and at what price? (Schedule for later, first date.)"""
        prefix = core.length_label(self.app, minutes)
        if not prefix:
            return {"offered": False, "seen": []}
        self._schedule_dates()
        nodes = screen()
        radio = self._length_radio(nodes, prefix)
        seen = [n["label"].split(",")[0].strip() for n in nodes
                if n["cls"] == "RadioButton" and re.match(r"^\d+(\.\d+)?\s*hr\b", n["label"].strip())]
        out = {"offered": radio is not None, "seen": seen}
        if radio is not None:
            p = [float(x.replace(",", "")) for x in MONEY_RX.findall(radio["label"])]
            out.update(price=p[0] if p else None, list_price=p[1] if len(p) > 1 else None, sold_out=False)
        app_home(self.app)
        return out


def _status_word(text: str) -> str:
    for word in ("Cancelled", "Canceled", "Completed", "Ongoing", "In progress", "On the way",
                 "Assigned", "Confirmed", "Scheduled", "Searching", "Finding", "Delayed", "Upcoming"):
        if word.lower() in text.lower():
            return word
    return "Upcoming"


READERS = {"pronto": Pronto, "snabbit": Snabbit}