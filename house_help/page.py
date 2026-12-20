"""The status page: one self-contained HTML file, rewritten after every check.

The data, the icon and the latest booking screenshot are embedded in the file, so it opens
straight from disk in any browser (no server, no network). It doesn't reload itself.
"""
from __future__ import annotations

import base64
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

from . import core
from . import settings as S
from .core import active_bookings, day_label, in_visit_window, iso, load, now, time_label

HERE = Path(__file__).resolve().parent
PAGE_NAME = "house-help.html"


def page_dir() -> Path:
    return core.DATA / "page"


def page_path() -> Path:
    return page_dir() / PAGE_NAME


def _icon() -> str:
    svg = (HERE / "icon.svg").read_bytes()
    return "data:image/svg+xml;base64," + base64.b64encode(svg).decode()


def _icon_png() -> str:
    """PNG copy of the icon: Safari (and iPhone home screens) don't use SVG favicons."""
    return "data:image/png;base64," + base64.b64encode((HERE / "icon-180.png").read_bytes()).decode()


def status() -> dict:
    st = core.ST
    meta = load("tracker.json", {})
    bookings = [b for b in active_bookings() if st.get(b["app"])]
    upcoming = [_public_booking(b) for b in bookings]
    next_visit = upcoming[0] if upcoming else None
    pref = None
    if st.get("preferred_slots"):
        try:
            pref = list(S.parse_window(st["preferred_slots"]))
        except S.SettingError:
            pref = None
    past = now() - timedelta(minutes=S.slots_every(st) + 1)
    out = {
        "generated_at": iso(now()),
        "timezone": core.TZ_NAME,
        "apps": S.apps_enabled(st),
        "setup": {a: {"enabled": bool(st.get(a)), "minutes": S.length(st, a), "cap": S.cap(st, a)}
                  for a in S.APPS},
        "intervals": {"slots_every": S.slots_every(st), "bookings_every": S.bookings_every(st),
                      "watch_every": S.watch_every(st),
                      "slots_from": st.get("slots_from"), "slots_until": st.get("slots_until")},
        "last_check": meta.get("last_check"),
        "last_ok_at": meta.get("last_ok_at"),
        "failure": ({k: meta["crash"].get(k) for k in ("since", "error")} if meta.get("crash") else None),
        "next_check_by": meta.get("next_check_by"),
        "wallet_alert": st.get("wallet_alert"),
        "wallets": {a: {k: w.get(k) for k in ("balance", "at", "low")}  # balance only, never rewards
                    for a, w in load("wallets.json", {}).items() if st.get(a)},
        "waiting": load("approvals.json", []),
        "next_visit": next_visit,
        "watches": [w for w in load("watches.json", []) if w.get("active", True)],
        "upcoming": upcoming[1:],
        "slots": {k: v for k, v in load("slots.json", {}).items() if k != "extra"},
        "refresh_times": [iso(t) for t in core.next_slot_refreshes(past, 50)],
        "preferred": pref,
        "fetch_running": load("fetch-running.json", None),
        "last_fetch": meta.get("last_fetch"),
        "changes": core.recent_changes(),
        "screen": None,
    }
    shot = core.DATA / "booking-screen.png"
    if next_visit and shot.exists() and in_visit_window(bookings[0]):
        out["screen"] = {"data": "data:image/png;base64," + base64.b64encode(shot.read_bytes()).decode(),
                         "at": iso(datetime.fromtimestamp(shot.stat().st_mtime, core.TZ))}
    return out


def render(data: dict) -> str:
    tmpl = (HERE / "page.html").read_text()
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return tmpl.replace("__ICON_PNG__", _icon_png()).replace("__ICON__", _icon()).replace("/*__STATUS__*/null", blob)


def export() -> Path | None:
    """Rewrite the page (atomically, so a reload never sees half a file). Safe to call any time."""
    if not core.ST.get("page", True):
        return None
    path = page_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(render(status()))
    os.replace(tmp, path)
    return path


def _public_booking(b: dict) -> dict:
    keep = ("id", "app", "date", "start", "minutes", "service", "status", "otp", "expert",
            "price", "first_seen", "last_seen", "original_start", "ends")
    out = {k: b.get(k) for k in keep}
    out["app_name"] = core.APP_NAMES[b["app"]]
    out["day_label"] = day_label(datetime.fromisoformat(b["date"]).date())
    out["time_label"] = core.when_label(b)
    out["otp_label"], out["otp"] = core.current_otp(b)
    return out