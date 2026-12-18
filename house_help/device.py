"""`setup` and `doctor`: find the phone, check it and both apps, and configure everything for it.

Output is one line per check:
  OK    ...           fine
  WARN  ...           works, but you should know
  NEEDS YOU: ...      a step only a person can do (plug in, tap Allow, log in); re-run afterwards
  FAIL  ...           something broke
Exit codes: 0 = done, 2 = waiting for a person, 1 = error.
"""
from __future__ import annotations

import fcntl
import re
import sys
import time
from pathlib import Path

from . import apps, core, page, phone
from . import settings as S
from .core import APP_NAMES, PACKAGES, iso, now

ENABLE_DEBUGGING = ("On the phone: Settings → About phone → tap Build number 7 times (Xiaomi: MIUI/OS version) "
                    "to turn on Developer options; then Developer options → turn on USB debugging (on Xiaomi phones "
                    "also 'USB debugging (Security settings)'). Connect the phone to this computer with a data USB "
                    "cable and tap Allow on 'Allow USB debugging?' (tick 'Always allow').")


class Waiting(Exception):
    """A person has to do something first."""


class Report:
    def __init__(self):
        self.lines: list[str] = []
        self.waiting = False
        self.failed = False

    def ok(self, text: str) -> None:
        self._out(f"OK    {text}")

    def warn(self, text: str) -> None:
        self._out(f"WARN  {text}")

    def need(self, text: str) -> None:
        self.waiting = True
        self._out(f"NEEDS YOU: {text}")

    def fail(self, text: str) -> None:
        self.failed = True
        self._out(f"FAIL  {text}")

    def _out(self, line: str) -> None:
        self.lines.append(line)
        print(line, flush=True)

    @property
    def code(self) -> int:
        return 1 if self.failed else 2 if self.waiting else 0


def _tty() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def pick_phone(r: Report, wanted: str | None) -> str | None:
    try:
        devs = phone.devices()
    except phone.PhoneError as e:
        r.need(str(e))
        return None
    if wanted:
        hit = [d for d in devs if d["serial"] == wanted]
        if not hit:
            seen = ", ".join(f"{d['serial']} ({d['model'] or d['state']})" for d in devs) or "none"
            r.need(f"phone {wanted} isn't connected (connected: {seen}). Plug it in, or run setup with "
                   f"--phone <serial> to use another one.")
            return None
        devs = hit
    if not devs:
        r.need("no phone found. " + ENABLE_DEBUGGING)
        return None
    for d in devs:
        if d["state"] == "unauthorized":
            r.need(f"the phone ({d['serial']}) hasn't allowed this computer yet. Unlock it and tap Allow on "
                   f"'Allow USB debugging?' (tick 'Always allow from this computer').")
        elif d["state"] == "offline":
            r.need(f"the phone ({d['serial']}) is offline. Unplug it and plug it back in.")
    ready = [d for d in devs if d["state"] == "device"]
    if r.waiting or not ready:
        return None
    if len(ready) > 1:
        if _tty():
            for i, d in enumerate(ready, 1):
                print(f"  {i}. {d['model'] or 'phone'} ({d['serial']})")
            pick = input("Which phone should House Help use? Number: ").strip()
            if pick.isdigit() and 1 <= int(pick) <= len(ready):
                return ready[int(pick) - 1]["serial"]
        listing = "; ".join(f"{d['model'] or 'phone'} = {d['serial']}" for d in ready)
        r.need(f"several phones are connected ({listing}). Run setup again with --phone <serial> for the one to use.")
        return None
    return ready[0]["serial"]


def phone_facts(r: Report) -> dict:
    def prop(name: str) -> str:
        return phone.adb("shell", "getprop", name).strip()
    w, h = phone.screen_size()
    dens = re.search(r"(\d+)\s*$", phone.adb("shell", "wm", "density").strip())
    facts = {"model": prop("ro.product.model"), "brand": prop("ro.product.manufacturer") or prop("ro.product.brand"),
             "android": prop("ro.build.version.release"), "sdk": prop("ro.build.version.sdk"),
             "width": w, "height": h, "density": int(dens.group(1)) if dens else None}
    r.ok(f"phone: {facts['brand']} {facts['model']}, Android {facts['android']}, screen {w}×{h}")
    if (w, h) != (phone.REF_W, phone.REF_H):
        r.ok(f"swipes and screen regions scaled from the 720×1650 reference ({w / 720:.2f}× wide, {h / 1650:.2f}× tall)")
    return facts


def check_lock_and_taps(r: Report, facts: dict) -> None:
    try:
        phone.wake()
        time.sleep(1)
        if re.search(r"deviceLocked=1", phone.adb("shell", "dumpsys", "trust")):
            r.need("the phone has a screen lock (PIN, pattern or password). House Help has to wake it on its own: "
                   "set Settings → Lock screen to None or Swipe.")
            return
        phone.adb("shell", "input", "keyevent", "KEYCODE_HOME")
        r.ok("the computer can wake the phone and press buttons")
    except phone.PhoneError as e:
        r.need(str(e))
        return
    if "xiaomi" in facts.get("brand", "").lower() and phone.adb("shell", "getprop", "persist.security.adbinput").strip() != "1":
        r.need("Xiaomi phones ignore taps from the computer until you turn on Developer options → "
               "'USB debugging (Security settings)'.")


def check_animations(r: Report, write: bool) -> None:
    keys = ("window_animation_scale", "transition_animation_scale", "animator_duration_scale")
    on = [k for k in keys if phone.adb("shell", "settings", "get", "global", k).strip() not in ("0", "0.0")]
    if not on:
        r.ok("phone animations are off (screens can be read)")
    elif write:
        phone.ensure_animations_off()
        r.ok("turned the phone's animations off (screens can't be read while they animate)")
    else:
        r.warn("phone animations are on; screens can't be read. `hermes house-help setup` turns them off.")


def app_version(app: str) -> str | None:
    if PACKAGES[app] not in phone.adb("shell", "pm", "list", "packages", PACKAGES[app]):
        return None
    m = re.search(r"versionName=(\S+)", phone.adb("shell", "dumpsys", "package", PACKAGES[app]))
    return m.group(1) if m else "?"


TESTED = {"pronto": "1.6.2", "snabbit": "5.9.0"}


def check_app(r: Report, app: str) -> str | None:
    """Installed, logged in, wallet readable, booking length offered and priced. Read-only."""
    name = APP_NAMES[app]
    ver = app_version(app)
    if ver is None:
        r.need(f"{name} isn't installed on the phone. Install it from the Play Store and log in, or run setup "
               f"with --set {app}=false to leave it out.")
        return None
    note = "" if ver == TESTED[app] else f" (tested with {TESTED[app]}; screens may differ in this version)"
    r.ok(f"{name} {ver} installed{note}")
    reader = apps.READERS[app]()
    try:
        nodes = reader.home()
    except apps.ReadError as e:
        if "logged out" in str(e):
            r.need(f"{name} is logged out. Open it on the phone and log in to your account.")
        else:
            r.fail(f"{name}: {e}")
        apps.go_home()
        return ver
    try:
        w = reader.wallet(nodes)
        bal = w.get("balance")
        r.ok(f"{name} logged in; wallet ₹{bal:g}" if bal is not None else f"{name} logged in; wallet not readable")
        alert = int(core.ST.get("wallet_alert", 0))
        if bal is not None and alert and bal < alert:
            r.warn(f"{name} wallet ₹{bal:g} is below your ₹{alert} alert. Top it up before booking.")
    except apps.ReadError as e:
        r.warn(f"{name}: {e}")
    L = S.length(core.ST, app)
    try:
        apps.app_home(app)
        res = reader.length_check(L)
    except apps.ReadError as e:
        r.fail(f"{name}: couldn't open its schedule screen: {e}")
        apps.go_home()
        return ver
    if res.get("offered") is None:
        r.warn(f"{name}: every date is sold out right now, so the {L}-minute option couldn't be checked. "
               f"Run `hermes house-help doctor` later.")
    elif not res.get("offered"):
        seen = ", ".join(res.get("seen") or []) or "none readable"
        r.need(f"{name} doesn't offer {L} minutes right now (it shows: {seen}). Pick another length with "
               f"--set {app}_length=<minutes>.")
    else:
        price = res.get("price")
        cap = S.cap(core.ST, app)
        if price is None:
            r.ok(f"{name} offers {L} min (price not shown: sold out today)")
        elif cap and price > cap:
            r.warn(f"{name} {L} min is listed at ₹{price:g}, above your ₹{cap} cap: every booking and watch will ask you first.")
        else:
            r.ok(f"{name} {L} min listed at ₹{price:g}" + (f" (within your ₹{cap} cap)" if cap else " (no cap: every booking asks you)"))
    apps.go_home()
    return ver


def run(write: bool, wanted_phone: str | None = None, set_setting=None, schedule_fn=None,
        soul_fn=None) -> int:
    """setup (write=True) or doctor (write=False)."""
    r = Report()
    st = core.ST
    for p in st.get("_problems", []):
        r.warn(f"setting ignored: {p}")
    enabled = S.apps_enabled(st)
    if not enabled:
        r.need("both apps are turned off. Turn one on with --set pronto=true or --set snabbit=true.")
        return r.code
    r.ok(f"apps: {', '.join(APP_NAMES[a] for a in enabled)}; lengths: "
         + ", ".join(f"{APP_NAMES[a]} {S.length(st, a)} min" for a in enabled)
         + f"; slots every {S.slots_every(st)} min, bookings every {S.bookings_every(st)} min, "
           f"watches every {S.watch_every(st)} min")
    serial = pick_phone(r, wanted_phone or st.get("phone_serial") or phone.device().get("serial"))
    if not serial:
        return r.code
    core.ST["phone_serial"] = serial
    try:
        facts = phone_facts(r)
    except phone.PhoneError as e:
        r.fail(str(e))
        return r.code
    saved = phone.device()
    if not write and saved and (saved.get("serial") != serial or (saved.get("width"), saved.get("height")) != (facts["width"], facts["height"])):
        r.need("this isn't the phone setup saw (serial or screen size changed). Run `hermes house-help setup`.")
    if write:
        # Save the phone now, so the app checks below already use its screen size.
        core.save("device.json", {**saved, "serial": serial, "adb": phone.adb_path(), **facts})
    check_lock_and_taps(r, facts)
    if r.waiting:
        return r.code
    check_animations(r, write)
    if not write and r.waiting:
        return r.code
    versions = {}
    with open(phone.lock_file(), "w") as pl:
        fcntl.flock(pl, fcntl.LOCK_EX)
        try:
            for app in enabled:
                versions[app] = check_app(r, app)
        finally:
            phone.screen_off()
    if write:
        core.save("device.json", {**phone.device(), "apps": versions, "checked_at": iso(now())})
        if set_setting and st.get("phone_serial") != serial:
            set_setting("phone_serial", serial)
        if r.code == 0:
            if schedule_fn:
                try:
                    r.ok(schedule_fn())
                except RuntimeError as e:
                    r.fail(str(e))
            if soul_fn:
                r.ok(soul_fn())
            path = page.export()
            if path:
                r.ok(f"status page: {path}")
    if r.code == 0:
        print("SETUP COMPLETE" if write else "ALL CHECKS PASSED", flush=True)
    elif r.code == 2:
        print("WAITING: do the NEEDS YOU steps above, then run the same command again.", flush=True)
    return r.code


def write_soul(home: Path, template: Path) -> str:
    """Give the agent its instructions. An existing different SOUL.md is kept as SOUL.md.bak-<time>."""
    text = template.read_text()
    owner = core.ST.get("owner_name")
    if owner:
        text = text.replace("{owner}", owner)
    else:
        text = text.replace("{owner}", "the user")
    target = home / "SOUL.md"
    if target.exists() and target.read_text().strip() and target.read_text() != text:
        backup = home / f"SOUL.md.bak-{now():%Y%m%d-%H%M%S}"
        backup.write_text(target.read_text())
        target.write_text(text)
        return f"agent instructions written to {target} (previous copy kept as {backup.name})"
    target.write_text(text)
    return f"agent instructions written to {target}"