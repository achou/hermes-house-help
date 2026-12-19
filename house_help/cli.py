"""`hermes house-help ...` and the agent's fast path `python3 -I <plugin>/hh.py --data <dir> ...`.

Both build the same argparse tree. Through Hermes (`Bridge` with the plugin context) every run
first saves the effective settings to `<data>/settings.json`; the fast path reads that snapshot
and can't change settings, run setup or touch the schedule.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from . import core
from . import settings as S

ROOT = Path(__file__).resolve().parent.parent  # the plugin's folder
HELP = "Book house help on Pronto and Snabbit through a phone on USB"


class Bridge:
    """What only the Hermes entry point has: the plugin's settings and the data folder."""

    def __init__(self, get, put, data_dir: Path):
        self.get, self.put, self.data_dir = get, put, data_dir

    def refresh(self) -> dict:
        values = S.effective(self.get)
        S.write_snapshot(self.data_dir, {k: v for k, v in values.items() if not k.startswith("_")})
        core.init(self.data_dir)
        core.ST.update({k: v for k, v in values.items() if k.startswith("_")})
        return values

    def set(self, key: str, raw) -> object:
        value = S.coerce(key, raw)
        self.put(key, value)
        return value


# -- argparse ------------------------------------------------------------------------------------

def build(p: argparse.ArgumentParser) -> None:
    sub = p.add_subparsers(dest="hh_cmd", metavar="<command>")
    s = sub.add_parser("setup", help="find the phone, check the apps, configure everything, schedule checks")
    s.add_argument("--phone", help="serial of the phone to use (when several are connected)")
    s.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="set a setting first (repeatable)")
    s.add_argument("--write-soul", action="store_true", help="give the agent its House Help instructions (SOUL.md)")
    s.add_argument("--yes", action="store_true", help="don't ask anything (for agents and scripts)")
    s.add_argument("--no-schedule", action="store_true", help="don't create the scheduled check")
    sub.add_parser("doctor", help="the same checks as setup; changes nothing")
    sub.add_parser("settings", help="every setting and its value")
    s = sub.add_parser("set", help="change one setting")
    s.add_argument("name")
    s.add_argument("value")
    sub.add_parser("status", help="upcoming visits, OTPs, wallets, watches, questions waiting")
    s = sub.add_parser("slots", help="open slots from the last refresh")
    s.add_argument("date", nargs="?")
    s.add_argument("--app", choices=("pronto", "snabbit"), help="default pick for this app only (the user named it)")
    s = sub.add_parser("refresh", help="check the apps now")
    s.add_argument("--slots", action="store_true", help="also refresh open slots (a few minutes)")
    s = sub.add_parser("watch", help="watch a day and book when a slot opens within your terms")
    ws = s.add_subparsers(dest="watch_cmd", metavar="add|list|stop|keep")
    w = ws.add_parser("add")
    w.add_argument("date")
    w.add_argument("time")
    w.add_argument("--window", type=int)
    w.add_argument("--apps")
    w.add_argument("--length", type=int)
    w.add_argument("--max-price", type=int)
    ws.add_parser("list")
    w = ws.add_parser("stop")
    w.add_argument("key")
    w = ws.add_parser("keep", help="keep a watch that paused because you booked another visit that day")
    w.add_argument("key")
    s = sub.add_parser("approval", help="(agent) questions waiting for the user")
    a = s.add_subparsers(dest="approval_cmd", metavar="add|list|clear")
    x = a.add_parser("add")
    x.add_argument("text", nargs="+")
    x.add_argument("--date")
    x.add_argument("--kind", default="booking")
    x.add_argument("--short", help="the question in a few words, for small screens (TRMNL)")
    a.add_parser("list")
    x = a.add_parser("clear")
    x.add_argument("key")
    s = sub.add_parser("booked", help="(agent) record a booking just made")
    s.add_argument("app")
    s.add_argument("date")
    s.add_argument("time")
    s.add_argument("minutes", type=int)
    s.add_argument("--price", type=float)
    s.add_argument("--otp")
    s = sub.add_parser("claim", help="(agent) keep the scheduled check off the phone while booking")
    s.add_argument("minutes", nargs="?", type=int, default=20)
    sub.add_parser("release", help="(agent) give the phone back to the scheduled check")
    s = sub.add_parser("page", help="where the status page is")
    s.add_argument("--open", action="store_true", help="open it in the browser")
    s = sub.add_parser("schedule", help="create, update or remove the scheduled check")
    s.add_argument("--off", action="store_true")
    s = sub.add_parser("phone", help="(agent) drive the phone: status, dump, find, tap, shot, ...")
    s.add_argument("action")
    s.add_argument("args", nargs="*")
    s = sub.add_parser("trmnl", help="TRMNL e-ink screen: status, push now, show the data, export the plugin ZIP")
    s.add_argument("trmnl_cmd", nargs="?", choices=("status", "push", "data", "zip"), default="status")
    s.add_argument("--out", help="folder for the ZIP (default: the current folder)")
    sub.add_parser("tick", help="(scheduler) the scheduled check")
    sub.add_parser("env", help="(agent) print the fast command for this agent")


PHONE_HELP = """phone actions:
  status                  connected? awake? battery, app in front
  wake | home | back      wake the phone / press Home / press Back
  done                    Home, then screen off (end every task with this)
  launch|restart <app>    open pronto | snabbit (restart = force-stop first, clears pop-ups)
  dump                    visible labels with tap centres; '*' clickable, '✓' selected, '✗' greyed out
  find <regex>            dump, filtered
  tap <x> <y>             tap this phone's screen position
  tapref <x> <y>          tap a position from the screen maps (720×1650), scaled to this phone
  taptext <regex>         tap the first visible label matching regex
  swipe <x1> <y1> <x2> <y2>
  shot [name]             screenshot; prints the PNG path
  size                    screen size and the scale from the screen maps"""


# -- commands ------------------------------------------------------------------------------------

def _phone(action: str, args: list[str]) -> int:
    from . import phone
    if action in ("help", "-h", "--help"):
        print(PHONE_HELP)
        return 0
    if not phone.connected():
        print("PHONE NOT CONNECTED (adb sees no phone) - check the USB cable and USB debugging")
        return 2
    changes = action in {"home", "back", "launch", "restart", "tap", "tapref", "taptext", "swipe"}
    with open(phone.lock_file(), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if changes or action in {"wake", "dump", "find", "shot"}:
            phone.wake()
        if action == "status":
            print(phone.status_line())
        elif action == "wake":
            print("focus", phone.focus())
        elif action == "home":
            phone.adb("shell", "input", "keyevent", "KEYCODE_HOME")
        elif action == "back":
            phone.adb("shell", "input", "keyevent", "KEYCODE_BACK")
        elif action == "done":
            phone.screen_off()
            print("home + screen off")
        elif action in ("launch", "restart"):
            pkg = core.PACKAGES.get(args[0], args[0])
            if action == "restart":
                phone.adb("shell", "am", "force-stop", pkg)
            phone.ensure_animations_off()
            phone.adb("shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1")
            time.sleep(4)
        elif action == "tap":
            phone.tap(int(args[0]), int(args[1]))
        elif action == "tapref":
            x, y = phone.X(float(args[0])), phone.Y(float(args[1]))
            phone.tap(x, y)
            print(f"tapped [{x},{y}]")
        elif action == "swipe":
            phone.swipe(*(int(a) for a in args[:4]))
        elif action == "taptext":
            nodes = phone.dump()
            if nodes is None:
                print("DUMP FAILED (animated screen) - use `phone shot`, then `phone tap x y`")
                return 1
            rx = re.compile(args[0], re.I)
            hit = next((n for n in nodes if n["label"] and rx.search(n["label"])), None)
            if hit is None:
                print("NO MATCH for", args[0])
                return 1
            phone.tap(hit["x"], hit["y"])
            print(f"tapped [{hit['x']},{hit['y']}] {hit['label'][:120]}")
        elif action == "dump":
            print(phone.show(phone.dump()))
        elif action == "find":
            print(phone.show(phone.dump(), re.compile(args[0], re.I)))
        elif action == "shot":
            print(phone.shot(args[0] if args else ""))
        elif action == "size":
            w, h = phone.screen_size()
            print(f"{w}x{h}; screen-map positions scale by {w / phone.REF_W:.3f} × {h / phone.REF_H:.3f}")
        else:
            print(PHONE_HELP)
            return 1
        if changes:
            time.sleep(phone.SETTLE)
    return 0


def _screen() -> None:
    """After the agent changes what the TRMNL screen shows: push it (quietly; never fails the command)."""
    if core.ST.get("trmnl_webhook_url"):
        from . import trmnl
        trmnl.safe_push()


def _settings_table() -> str:
    lines = []
    for key, (typ, default, choices, label, _desc) in S.SCHEMA.items():
        val = core.ST.get(key)
        if key == "trmnl_webhook_url" and val:
            from . import trmnl
            val = trmnl.mask(str(val))
        allowed = f"  [{', '.join(c for c in choices if c)}]" if choices else ""
        mark = "" if val == default else "   (changed)"
        lines.append(f"{key:24} = {val!s:16}{mark}  {label}{allowed}")
    for p in core.ST.get("_problems", []):
        lines.append(f"! ignored a bad value: {p}")
    return "\n".join(lines)


def _run_tracker(mode: str, *flags: str, bridge: Bridge | None) -> int:
    from . import tracker
    if bridge is None:
        return tracker.guarded(mode, *flags)
    # Through Hermes: run in a child process, so its time limits and signal handlers stay its own.
    cmd = [sys.executable, "-I", str(ROOT / "hh.py"), "--data", str(core.DATA), mode, *flags]
    return subprocess.run(cmd).returncode


def _soul_fn():
    from . import device, schedule
    return lambda: device.write_soul(schedule.hermes_home(), ROOT / "examples" / "SOUL.md")


def _ask_choices(bridge: Bridge) -> None:
    """Interactive setup: confirm the main choices (defaults in brackets)."""
    print("House Help setup. Press Enter to keep the value in brackets.")
    for key in ("pronto", "snabbit", "pronto_length", "snabbit_length", "pronto_price_cap",
                "snabbit_price_cap", "wallet_alert", "owner_name"):
        if key.startswith("snabbit_") and not core.ST.get("snabbit") or key.startswith("pronto_") and not core.ST.get("pronto"):
            continue
        _t, _d, choices, label, _desc = S.SCHEMA[key]
        allowed = f" ({'/'.join(c for c in choices if c)})" if choices else ""
        while True:
            raw = input(f"  {label}{allowed} [{core.ST.get(key)}]: ").strip()
            if not raw:
                break
            try:
                core.ST[key] = bridge.set(key, raw)
                break
            except S.SettingError as e:
                print(f"  {e}")
    bridge.refresh()


def dispatch(args: argparse.Namespace, bridge: Bridge | None) -> int:
    from . import page, state
    cmd = getattr(args, "hh_cmd", None)
    if cmd is None:
        print("Usage: hermes house-help <command>  (see `hermes house-help --help`)")
        return 1
    needs_hermes = {"setup", "set", "schedule"}
    if bridge is None and cmd in needs_hermes:
        print(f"Run this through Hermes: hermes house-help {cmd} ...")
        return 1
    try:
        if cmd == "setup":
            from . import device, schedule
            for item in args.set:
                key, _, raw = item.partition("=")
                bridge.set(key.strip(), raw)
            bridge.refresh()
            interactive = sys.stdin.isatty() and sys.stdout.isatty() and not args.yes
            if interactive:
                _ask_choices(bridge)
            soul = None
            if args.write_soul:
                soul = _soul_fn()
            elif interactive and input("Write this agent's instructions (SOUL.md) for House Help? [Y/n] ").strip().lower() in ("", "y", "yes"):
                soul = _soul_fn()
            return device.run(True, args.phone, set_setting=lambda k, v: bridge.set(k, v),
                              schedule_fn=None if args.no_schedule else schedule.ensure, soul_fn=soul)
        if cmd == "doctor":
            from . import device, trmnl
            rc = device.run(False)
            if core.ST.get("trmnl_webhook_url"):
                print(trmnl.status())
            return rc
        if cmd == "settings":
            print(_settings_table())
            print("\nChange with: hermes house-help set <name> <value>")
            return 0
        if cmd == "set":
            value = bridge.set(args.name, args.value)
            bridge.refresh()
            from . import trmnl
            print(f"{args.name} = {trmnl.mask(str(value)) if args.name == 'trmnl_webhook_url' else value}")
            if args.name in ("slots_every", "bookings_every", "watch_every"):
                from . import schedule
                if schedule.saved().get("job_id"):
                    print(schedule.ensure())
            page.export()
            if args.name == "trmnl_webhook_url" and value:
                print(trmnl.safe_push(force=True))
            elif core.ST.get("trmnl_webhook_url"):
                trmnl.safe_push()
            return 0
        if cmd == "status":
            print(state.status())
            return 0
        if cmd == "slots":
            print(state.slots(args.date, args.app))
            return 0
        if cmd == "refresh":
            return _run_tracker("refresh", *(["--slots"] if args.slots else []), bridge=bridge)
        if cmd == "tick":
            if bridge is not None:
                from . import schedule
                try:
                    if schedule.saved().get("job_id") and not schedule.in_step():
                        schedule.ensure()  # the intervals changed in the Desktop form
                except Exception as e:  # noqa: BLE001 - never let this stop the check itself
                    with open(core.DATA / "tracker-error.log", "a") as f:
                        f.write(f"{core.iso(core.now())} schedule update failed: {e}\n")
            return _run_tracker("tick", bridge=bridge)
        if cmd == "watch":
            sub = args.watch_cmd or "list"
            if sub == "add":
                apps_ = args.apps.split(",") if args.apps else None
                print(state.watch_add(args.date, args.time, args.window, apps_, args.length, args.max_price))
            elif sub == "stop":
                print(state.watch_stop(args.key))
            elif sub == "keep":
                print(state.watch_keep(args.key))
            else:
                print(state.watch_list())
            page.export()
            if sub != "list":
                _screen()
            return 0
        if cmd == "approval":
            sub = args.approval_cmd or "list"
            if sub == "add":
                print(state.approval_add(" ".join(args.text), args.date, args.kind, args.short))
            elif sub == "clear":
                print(state.approval_clear(args.key))
            else:
                print(state.approval_list())
            page.export()
            if sub != "list":
                _screen()
            return 0
        if cmd == "booked":
            print(state.booked(args.app, args.date, args.time, args.minutes, args.price, args.otp))
            page.export()
            _screen()
            return 0
        if cmd == "claim":
            print(state.claim(args.minutes))
            return 0
        if cmd == "release":
            print(state.release())
            return 0
        if cmd == "trmnl":
            from . import trmnl
            sub = args.trmnl_cmd
            if sub == "push":
                print(trmnl.safe_push(force=True))
            elif sub == "data":
                data = trmnl.body()
                print(json.dumps(json.loads(data)["merge_variables"], ensure_ascii=False, indent=1))
                print(f"\n{len(data)} bytes (TRMNL takes up to {trmnl.LIMIT})")
            elif sub == "zip":
                path = trmnl.export_zip(Path(args.out or ".").expanduser().resolve())
                print(path)
                print("TRMNL: Plugins → Private Plugin → Import new → choose this file. Then copy its Webhook URL "
                      "and run: hermes house-help set trmnl_webhook_url <URL>")
            else:
                print(trmnl.status())
            return 0
        if cmd == "page":
            path = page.export() or page.page_path()
            print(path)
            if args.open:
                opener = "open" if sys.platform == "darwin" else "xdg-open"
                subprocess.Popen([opener, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return 0
        if cmd == "schedule":
            from . import schedule
            print(schedule.off() if args.off else schedule.ensure())
            return 0
        if cmd == "phone":
            return _phone(args.action, args.args)
        if cmd == "env":
            print(f'export HH="{sys.executable} -I {ROOT / "hh.py"} --data {core.DATA}"')
            return 0
    except (S.SettingError, ValueError) as e:
        print(f"ERROR: {e}")
        return 1
    except Exception as e:  # noqa: BLE001 - one readable line instead of a traceback
        from .phone import PhoneError
        if isinstance(e, PhoneError):
            print(f"ERROR: {e}")
            return 1
        raise
    print(f"unknown command {cmd}")
    return 1


def direct_main(argv: list[str]) -> int:
    """The fast path: python3 -I hh.py --data <dir> <command> ..."""
    p = argparse.ArgumentParser(prog="hh", description=HELP)
    p.add_argument("--data", default=os.environ.get("HOUSE_HELP_DATA"))
    build(p)
    args = p.parse_args(argv)
    if not args.data:
        print("--data <dir> is required (get the full command from `hermes house-help env`)")
        return 1
    core.init(Path(args.data))
    return dispatch(args, None)